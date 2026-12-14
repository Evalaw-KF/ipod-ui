#!/usr/bin/env python3
"""ADD-ONLY two-way sync between a Rockbox iPod and the Navidrome music share.

Usage:
  tools/.venv/bin/python tools/ipod_sync.py                 # dry run (default)
  tools/.venv/bin/python tools/ipod_sync.py --apply         # do it
  tools/.venv/bin/python tools/ipod_sync.py --apply --eject # and eject the iPod
Options: [--ipod "/Volumes/EVAN'S IPOD"] [--server /Volumes/music]
         [--no-to-server] [--no-to-ipod] [--out <reports parent>] [--wait 120]
         [--lyrics]   # afterwards add missing .lrc lyrics (tools/fetch_lyrics.py)

What it does
  1. waits (default 120 s) for both mounts (iPod is recognised by <ipod>/.rockbox)
  2. runs tools/library_report.py's scan + matching (writes reports/library-report-<ts>/)
  3. plans, in the same report folder (plan_to_ipod.csv, plan_to_server.csv):
       to the iPod : every Navidrome-only song -> <ipod>/Music/Songs/<Main Artist> - <Title>.<ext>
       to the server: every iPod-only song (except duplicate extras the report
                      marks "could remove") via tools/copy_to_server.py
  4. --apply performs the plan using copy_to_server.copy_one (O_EXCL .part,
     fsync, size+SHA-256 verify, fresh existence check, rename).

SAFETY: nothing is ever overwritten, moved or deleted on either side. Only
deletions: this tool's own `.part` temp files, and on the SERVER the 4 KB
AppleDouble `._<name>` files (exact size 4096, magic 00 05 16 07) that macOS
creates beside files / folders this very run created. `._` files on the iPod
are left alone (Rockbox ignores names starting with '.').
Exit status is non-zero if anything failed or the run was interrupted.
"""
import argparse
import csv
import datetime as dt
import os
import shutil
import subprocess
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copy_to_server as cts          # noqa: E402
import library_report as lr           # noqa: E402

MAX_NAME_BYTES = 200
APPLEDOUBLE_MAGIC = b"\x00\x05\x16\x07"
FAT_BAD = '/\\:*?"<>|'
SPACE_MARGIN = 64 * 1024 * 1024       # keep this much free on the iPod
COLS = cts.COLS


# ------------------------------------------------------------------ helpers
def human_gb(n):
    return "%.2f GB" % (n / 1e9)


def wait_for_mounts(ipod, server, seconds):
    """Return when both mounts look ready, else exit with a clear error."""
    deadline = time.time() + seconds
    announced = False
    while True:
        miss = []
        if not os.path.isdir(os.path.join(ipod, ".rockbox")):
            miss.append("iPod (no %s)" % os.path.join(ipod, ".rockbox"))
        if not os.path.isdir(server):
            miss.append("music share (%s is not a directory)" % server)
        if not miss:
            return
        if time.time() >= deadline:
            sys.exit("ERROR: not mounted after %ds: %s. Nothing was done." % (seconds, "; ".join(miss)))
        if not announced:
            print("Waiting up to %ds for: %s" % (seconds, "; ".join(miss)), file=sys.stderr)
            announced = True
        time.sleep(2)


def fat_clean(s):
    s = unicodedata.normalize("NFC", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Cc")
    for ch in FAT_BAD:
        s = s.replace(ch, "_")
    return " ".join(s.split())


def main_artist(rec):
    a = rec.get("albumartist") or rec.get("artist") or ""
    return a.split(";")[0].strip()


def fit(stem, suffix, ext):
    """stem+suffix+ext within MAX_NAME_BYTES; the stem is what gets trimmed."""
    room = MAX_NAME_BYTES - len((suffix + ext).encode("utf-8"))
    while len(stem.encode("utf-8")) > room:
        stem = stem[:-1]
    stem = stem.rstrip(". ")
    return (stem or "_") + suffix + ext


def fkey(name):
    """FAT is case-insensitive."""
    return unicodedata.normalize("NFC", name).casefold()


def ipod_name(rec, taken, in_dir_names):
    """Pick a non-colliding file name; `taken` = keys of existing + planned names."""
    ext = os.path.splitext(rec["path"])[1].lower()
    stem = fat_clean("%s - %s" % (main_artist(rec), rec["title"])).lstrip(". ").rstrip(". ")
    notes = []
    name = fit(stem, "", ext)
    if fkey(name) in taken:
        album = fat_clean(rec.get("album") or "").strip(". ")
        if album:
            name = fit(stem, " (%s)" % album, ext)
            notes.append("name collision; added album")
        n = 2
        while fkey(name) in taken:
            name = fit(stem, " (%d)" % n, ext)
            if "(%d)" % n not in notes:
                notes = ["name collision; numbered"]
            n += 1
    taken.add(fkey(name))
    return name, "; ".join(notes)


# -------------------------------------------------------------------- plans
def plan_to_ipod(only_navi, ipod):
    songs = os.path.join(ipod, "Music", "Songs")
    try:
        taken = {fkey(n) for n in os.listdir(songs)}
    except (FileNotFoundError, NotADirectoryError):
        taken = set()
    plan = []
    for rec in only_navi:
        r = dict(source=rec["path"], status="COPY", dest="", note="", size=rec["size"],
                 artist=main_artist(rec), album=rec["album"], title=rec["title"])
        if not os.path.isfile(rec["path"]):
            r["status"] = "SKIP-MISSING-SOURCE"
            plan.append(r)
            continue
        name, note = ipod_name(rec, taken, None)
        r["dest"], r["note"] = os.path.join(songs, name), note
        plan.append(r)
    return plan


def plan_to_server(only_ipod, dup_rows, server):
    extras = {r["path"] for r in dup_rows if r.get("suggestion") == "could remove"}
    tree = cts.DestTree(server)
    reserved, seen, plan = set(), set(), []
    for rec in only_ipod:
        if rec["path"] in extras:
            plan.append(dict(source=rec["path"], status="SKIP-DUPLICATE-EXTRA", dest="",
                             artist=rec["artist"], album=rec["album"], title=rec["title"],
                             size=rec["size"], note="duplicate extra on iPod (report: could remove)"))
            continue
        plan.append(cts.plan_row(rec["path"], tree, server, reserved, seen))
    return plan


# ------------------------------------------------------------ AppleDouble
def is_appledouble(path):
    try:
        if os.path.getsize(path) != 4096:
            return False
        with open(path, "rb") as f:
            return f.read(4) == APPLEDOUBLE_MAGIC
    except OSError:
        return False


def clean_appledouble(server, directory, names):
    """Delete ._<name> in `directory` for each name, only if it is a real 4 KB AppleDouble."""
    removed = []
    for n in names:
        p = os.path.join(directory, "._" + n)
        if os.path.lexists(p) and is_appledouble(p):
            assert os.path.commonpath([os.path.realpath(p), os.path.realpath(server)]) == os.path.realpath(server)
            try:
                os.unlink(p)
                removed.append(p)
            except OSError:
                pass
    return removed


# --------------------------------------------------------------------- apply
def apply_plan(plan, root, label, is_server, state):
    """Copy every COPY/CONFLICT row with cts.copy_one. Returns result rows."""
    todo = [r for r in plan if r["status"] in ("COPY", "CONFLICT")]
    results, created_dirs, removed = [], [], []
    done_bytes, t0 = 0, time.time()
    n = 0
    for r in plan:
        r = dict(r)
        if r["status"] in ("COPY", "CONFLICT"):
            planned = r["status"]
            d = os.path.dirname(r["dest"])
            pre = [p for p in (os.path.dirname(d), d) if p != root and not os.path.isdir(p)]
            st, note = cts.copy_one(r["source"], r["dest"], root)
            for p in pre:
                if os.path.isdir(p):
                    created_dirs.append(p)
            r["note"] = (r["note"] + "; " if r["note"] else "") + note
            if st == "COPIED":
                n += 1
                done_bytes += int(r["size"])
                if planned == "CONFLICT":
                    r["note"] += "; (was CONFLICT)"
                if is_server:
                    fn = os.path.basename(r["dest"])
                    removed += clean_appledouble(root, d, [fn, fn + ".part"])
                if n % 25 == 0:
                    print("  [%s] copied %d/%d  %.0f MB  %.1f MB/s" % (
                        label, n, len(todo), done_bytes / 1e6,
                        done_bytes / 1e6 / max(time.time() - t0, 1e-6)), file=sys.stderr)
            r["status"] = st
        results.append(r)
    if is_server:
        for p in created_dirs:
            removed += clean_appledouble(root, os.path.dirname(p), [os.path.basename(p)])
    state["removed"] += removed
    return results


def count(rows):
    c = {}
    for r in rows:
        c[r["status"]] = c.get(r["status"], 0) + 1
    return c


# ---------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Add-only iPod <-> Navidrome sync (dry run unless --apply)")
    ap.add_argument("--ipod", default="/Volumes/EVAN'S IPOD")
    ap.add_argument("--server", default="/Volumes/music")
    ap.add_argument("--apply", action="store_true", help="really copy (default: dry run)")
    ap.add_argument("--no-to-server", action="store_true", help="skip iPod -> server")
    ap.add_argument("--no-to-ipod", action="store_true", help="skip server -> iPod")
    ap.add_argument("--lyrics", action="store_true",
                    help="afterwards fetch missing .lrc lyrics for both sides (tools/fetch_lyrics.py, same --apply mode)")
    ap.add_argument("--eject", action="store_true", help="diskutil eject the iPod at the end")
    ap.add_argument("--wait", type=int, default=120, help="seconds to wait for mounts (default 120)")
    ap.add_argument("--out", help="parent folder for the report (default <project>/reports)")
    args = ap.parse_args()
    apply = args.apply
    cts.APPLY = apply
    ipod, server = os.path.abspath(args.ipod), os.path.abspath(args.server)

    ri, rs = os.path.realpath(ipod), os.path.realpath(server)
    if ri == rs or ri.startswith(rs + os.sep) or rs.startswith(ri + os.sep):
        sys.exit("ERROR: --ipod and --server must be separate, non-nested folders.")
    wait_for_mounts(ipod, server, args.wait)

    rep = lr.run_report(ipod, server, args.out)
    outdir = rep["outdir"]
    rout = os.path.realpath(outdir)
    for root in (ri, rs):
        if rout == root or rout.startswith(root + os.sep):
            sys.exit("ERROR: report folder %s is inside a device; refusing." % outdir)

    # ---- plans (read-only)
    p_ipod = [] if args.no_to_ipod else plan_to_ipod(rep["only_navi"], ipod)
    p_srv = [] if args.no_to_server else plan_to_server(rep["only_ipod"], rep["dup_rows"], server)
    cts.write_csv(os.path.join(outdir, "plan_to_ipod.csv"), p_ipod, COLS)
    cts.write_csv(os.path.join(outdir, "plan_to_server.csv"), p_srv, COLS)

    sel = ("COPY", "CONFLICT")
    ipod_bytes = sum(int(r["size"]) for r in p_ipod if r["status"] in sel)
    srv_bytes = sum(int(r["size"]) for r in p_srv if r["status"] in sel)
    free = shutil.disk_usage(ipod).free
    space_ok = ipod_bytes + SPACE_MARGIN <= free

    print("\n=== PLAN (%s) ===" % ("APPLY" if apply else "DRY RUN"))
    print("iPod   -> server: %s  | %s" % ("%d files, %s" % (
        sum(1 for r in p_srv if r["status"] in sel), human_gb(srv_bytes)), dict(sorted(count(p_srv).items()))))
    print("server -> iPod  : %s  | %s  (iPod free %s)" % ("%d files, %s" % (
        sum(1 for r in p_ipod if r["status"] in sel), human_gb(ipod_bytes)), dict(sorted(count(p_ipod).items())), human_gb(free)))
    if not space_ok:
        print("WARNING: not enough free space on the iPod for the server -> iPod copy.")
    for title, plan in (("TO SERVER", p_srv), ("TO IPOD", p_ipod)):
        for r in plan:
            if r["status"] in sel:
                print("  %s  %s" % (title, r["dest"]))
    print("report folder: %s" % outdir)

    state = dict(removed=[])
    res_srv, res_ipod = p_srv, p_ipod
    interrupted = False
    if apply:
        res_srv, res_ipod = [], []
        try:
            if p_srv:
                res_srv = apply_plan(p_srv, server, "to server", True, state)
            if p_ipod:
                if space_ok:
                    res_ipod = apply_plan(p_ipod, ipod, "to iPod", False, state)
                else:
                    res_ipod = [dict(r, status="FAILED" if r["status"] in sel else r["status"],
                                     note="not enough free space on iPod" if r["status"] in sel else r["note"])
                                for r in p_ipod]
        except KeyboardInterrupt:
            interrupted = True
            if cts.Part.current and os.path.exists(cts.Part.current):
                try:
                    os.unlink(cts.Part.current)          # our own .part
                except OSError:
                    pass
            print("\nInterrupted; stray .part removed. Re-run --apply to resume.", file=sys.stderr)
        cts.write_csv(os.path.join(outdir, "result_to_server.csv"), res_srv, COLS)
        cts.write_csv(os.path.join(outdir, "result_to_ipod.csv"), res_ipod, COLS)

    # ---- summary
    verb = "Copied" if apply else "Would copy"
    ok = "COPIED" if apply else None
    def done(rows):
        return [r for r in rows if (r["status"] == "COPIED" if apply else r["status"] in sel)]
    L = ["# ipod_sync %s" % ("APPLY" if apply else "DRY RUN"), ""]
    L.append("%s to server: %d files, %s" % (verb, len(done(res_srv)), human_gb(sum(int(r["size"]) for r in done(res_srv)))))
    L.append("%s to iPod:   %d files, %s" % (verb, len(done(res_ipod)), human_gb(sum(int(r["size"]) for r in done(res_ipod)))))
    for title, rows in (("to server", res_srv), ("to iPod", res_ipod)):
        skipped = [r for r in rows if r["status"].startswith("SKIP")]
        L.append("")
        L.append("Skipped %s: %d" % (title, len(skipped)))
        why = {}
        for r in skipped:
            why[r["status"]] = why.get(r["status"], 0) + 1
        L += ["  - %s: %d" % kv for kv in sorted(why.items())]
        for r in skipped[:25]:
            L.append("    %s  %s" % (r["status"], r["source"]))
    if apply:
        L += ["", "AppleDouble ._ files removed on server (%d):" % len(state["removed"])]
        L += ["  - " + p for p in state["removed"]]
    failed = [r for r in res_srv + res_ipod if r["status"] == "FAILED"]
    L += ["", "FAILED (%d):" % len(failed)] + ["  - %s: %s" % (r["source"], r["note"]) for r in failed]
    if interrupted:
        L.append("\nINTERRUPTED - re-run with --apply to resume.")
    with open(os.path.join(outdir, "sync_summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n=== SUMMARY ===\n" + "\n".join(L))

    rc = 130 if interrupted else (2 if failed else 0)
    if args.lyrics:
        if rc:
            print("Not fetching lyrics: sync had failures/was interrupted.", file=sys.stderr)
        else:
            import fetch_lyrics                       # lazy: it imports this module too
            print("\n=== LYRICS (%s) ===" % ("APPLY" if apply else "DRY RUN"))
            rc = fetch_lyrics.run(ipod, server, apply=apply, wait=args.wait, out=args.out)["rc"]
            cts.APPLY = apply
    if args.eject:
        if rc:
            print("Not ejecting: run had failures/was interrupted.", file=sys.stderr)
        else:
            e = subprocess.run(["diskutil", "eject", ipod], capture_output=True, text=True)
            print("eject: " + (e.stdout + e.stderr).strip())
            if e.returncode:
                rc = 3
    sys.exit(rc)


if __name__ == "__main__":
    main()

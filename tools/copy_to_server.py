#!/usr/bin/env python3
"""ADD-ONLY copy of iPod-only songs onto the Navidrome music share.

Usage:
  tools/.venv/bin/python tools/copy_to_server.py \
      --list reports/library-report-XXXX/only_on_ipod.csv --dest /Volumes/music \
      [--apply] [--log reports/copy-to-server-XXXX]

DEFAULT IS A DRY RUN: nothing is written to --dest (the only things written
are plan.csv / summary.md in the reports folder, which is refused if it is
under /Volumes). With --apply the plan is carried out.

SAFETY (add-only)
  * Never overwrites, moves, renames or deletes anything that already exists.
    The only remove call in this file deletes a `<name>.part` file that this
    script created (or a stale one whose name is exactly <planned dest>.part).
  * Files are written as `<dest>.part` with plain read/write (no xattrs, no
    metadata copying => no ._ AppleDouble files), fsync'd, verified (size +
    SHA-256 vs the source) and only then renamed to the final name, after a
    fresh existence check (case-insensitive).
  * Existing folders are reused (case/Unicode/dash/quote-insensitive match).
  * Ctrl-C leaves at most one .part file, which is removed before exiting.

DESTINATION LAYOUT
  <Artist>/<Album> (<Year>)/<NN> <Title>.<ext>
  multi-disc: <D>-<NN> <Title>; no track: <Title>; no album: <Artist>/Unknown Album/
  Artist = albumartist, else artist.

PLAN STATUSES
  COPY, SKIP-EXISTS, SKIP-MISSING-SOURCE, SKIP-NO-TAGS, SKIP-DUPLICATE-ROW,
  CONFLICT (two sources map to the same path in this run; 2nd gets " (2)").
  Apply adds COPIED and FAILED.
"""
import argparse
import csv
import datetime as dt
import errno
import hashlib
import os
import re
import sys
import time
import unicodedata

try:
    import mutagen
except ImportError:
    sys.exit("mutagen not found. Run with tools/.venv/bin/python")

APPLY = False          # set from --apply; every write path asserts this
MAX_COMPONENT = 150    # bytes (UTF-8) per path component
CHUNK = 1024 * 1024

# ------------------------------------------------------------ normalisation
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−﹘﹣－"), "-")
_QUOTES = dict.fromkeys(map(ord, "‘’‚‛′´`ʼ"), "'")
_QUOTES.update(dict.fromkeys(map(ord, "“”„‟″"), '"'))
YEAR_SUFFIX = re.compile(r"\s*\((\d{4})\)\s*$")


def nkey(s):
    """Comparison key: NFC, dashes/quotes unified, casefold, spaces collapsed."""
    s = unicodedata.normalize("NFC", s or "").translate(_DASHES).translate(_QUOTES)
    s = unicodedata.normalize("NFC", s.casefold())
    return re.sub(r"\s+", " ", s).strip().rstrip(". ")


def sanitize(name, reserve=0):
    """Make one path component SMB/FAT safe; cap at MAX_COMPONENT-reserve bytes."""
    s = unicodedata.normalize("NFC", name or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Cc")
    s = re.sub(r"\s*:\s*", " - ", s)
    s = s.replace("/", "-").replace("\\", "-").replace("|", "-")
    s = s.replace('"', "'")
    for ch in "?*<>":
        s = s.replace(ch, "")
    s = re.sub(r"\s+", " ", s).strip()
    s = s.lstrip(".").strip()            # no hidden / ._-looking names
    limit = MAX_COMPONENT - reserve
    while len(s.encode("utf-8")) > limit:
        s = s[:-1]
    s = s.rstrip(". ")
    return s or "_"


# --------------------------------------------------------------- tag reading
def _first(tags, *names):
    if not tags:
        return ""
    for n in names:
        try:
            v = tags.get(n)
        except Exception:
            v = None
        if v:
            if isinstance(v, (list, tuple)):
                v = v[0] if v else ""
            return str(v).strip()
    return ""


def _int_prefix(s):
    m = re.match(r"\s*(\d+)", s or "")
    return int(m.group(1)) if m else 0


def read_tags(path):
    """Returns dict(artist, albumartist, album, title, year, track, disc, disctotal)."""
    audio = mutagen.File(path, easy=True)
    if audio is None:
        raise ValueError("unrecognised format")
    t = audio.tags
    disc_raw = _first(t, "discnumber", "TPOS")
    disctotal = _int_prefix(_first(t, "disctotal", "totaldiscs"))
    if "/" in disc_raw:
        disctotal = max(disctotal, _int_prefix(disc_raw.split("/", 1)[1]))
    m = re.match(r"\s*(\d{4})", _first(t, "date", "year", "TDRC"))
    return dict(
        artist=_first(t, "artist", "TPE1"),
        albumartist=_first(t, "albumartist", "TPE2", "aART"),
        album=_first(t, "album", "TALB"),
        title=_first(t, "title", "TIT2"),
        year=m.group(1) if m else "",
        track=_int_prefix(_first(t, "tracknumber", "TRCK")),
        disc=_int_prefix(disc_raw),
        disctotal=disctotal,
    )


# ------------------------------------------------------------ destination tree
class DestTree:
    """Cached, read-only view of the destination plus names planned in this run."""

    def __init__(self, root):
        self.root = root
        self._cache = {}     # dirpath -> set of names (real + planned)
        self.planned_dirs = set()

    def names(self, d):
        if d not in self._cache:
            try:
                self._cache[d] = set(os.listdir(d))
            except (FileNotFoundError, NotADirectoryError):
                self._cache[d] = set()
        return self._cache[d]

    def isdir(self, d):
        return d in self.planned_dirs or os.path.isdir(d)

    def find_dir(self, parent, wanted_name, album=None):
        """-> (name, how). how in exact|normalised|no-year|other-year|new."""
        cands = sorted(n for n in self.names(parent) if self.isdir(os.path.join(parent, n)))
        if wanted_name in cands:
            return wanted_name, "exact"
        wk = nkey(wanted_name)
        for n in cands:
            if nkey(n) == wk:
                return n, "normalised"
        if album is not None:
            ak = nkey(album)
            wy = YEAR_SUFFIX.search(wanted_name)
            for n in cands:
                if nkey(n) == ak:
                    return n, "no-year"
            for n in cands:
                m = YEAR_SUFFIX.search(n)
                if m and nkey(n[:m.start()]) == ak:
                    return n, ("other-year" if wy else "no-year")
        return wanted_name, "new"

    def add_dir(self, parent, name):
        p = os.path.join(parent, name)
        self.names(parent).add(name)
        self.planned_dirs.add(p)
        self._cache.setdefault(p, set())

    def has_file(self, d, fname):
        k = nkey(fname)
        return any(nkey(n) == k for n in self.names(d))


def build_dest_name(tags, ext):
    artist = tags["albumartist"] or tags["artist"]
    artist_dir = sanitize(artist)
    if tags["album"]:
        album_plain = sanitize(tags["album"], reserve=7 if tags["year"] else 0)
        album_dir = "%s (%s)" % (album_plain, tags["year"]) if tags["year"] else album_plain
    else:
        album_plain, album_dir = "Unknown Album", "Unknown Album"
    prefix = ""
    if tags["track"] > 0:
        if tags["disc"] > 1 or tags["disctotal"] > 1:
            prefix = "%d-%02d " % (max(tags["disc"], 1), tags["track"])
        else:
            prefix = "%02d " % tags["track"]
    ext = ext.lower()
    stem = sanitize(prefix + tags["title"], reserve=len(ext.encode()) + 4)
    return artist_dir, album_plain, album_dir, stem, ext


# ------------------------------------------------------------------ planning
def plan_row(src, tree, dest_root, reserved, seen_src):
    r = dict(source=src, status="", dest="", note="", size=0, artist="", album="",
             title="", artist_dir="", album_dir="")
    if src in seen_src:
        r["status"] = "SKIP-DUPLICATE-ROW"
        return r
    seen_src.add(src)
    if not os.path.isfile(src):
        r["status"] = "SKIP-MISSING-SOURCE"
        return r
    r["size"] = os.path.getsize(src)
    try:
        tags = read_tags(src)
    except Exception as e:
        r["status"] = "SKIP-NO-TAGS"
        r["note"] = "%s: %s" % (type(e).__name__, str(e)[:100])
        return r
    r.update(artist=tags["albumartist"] or tags["artist"], album=tags["album"], title=tags["title"])
    if not tags["title"] or not (tags["albumartist"] or tags["artist"]):
        r["status"] = "SKIP-NO-TAGS"
        r["note"] = "missing title or artist"
        return r

    a_want, album_plain, al_want, stem, ext = build_dest_name(tags, os.path.splitext(src)[1])
    notes = []
    a_dir, how = tree.find_dir(dest_root, a_want)
    if how == "normalised":
        notes.append("reuse artist folder '%s'" % a_dir)
    a_path = os.path.join(dest_root, a_dir)
    if how == "new":
        tree.add_dir(dest_root, a_dir)
    al_dir, how2 = tree.find_dir(a_path, al_want, album=album_plain)
    if how2 in ("normalised", "no-year", "other-year"):
        notes.append("reuse album folder '%s' (%s)" % (al_dir, how2))
    al_path = os.path.join(a_path, al_dir)
    if how2 == "new":
        tree.add_dir(a_path, al_dir)
    r["artist_dir"], r["album_dir"] = a_dir, al_dir

    fname = stem + ext
    status = "COPY"
    key = nkey(os.path.join(a_dir, al_dir, fname))
    if key in reserved:
        n = 2
        while True:
            fname = "%s (%d)%s" % (stem, n, ext)
            if nkey(os.path.join(a_dir, al_dir, fname)) not in reserved:
                break
            n += 1
        status = "CONFLICT"
        notes.append("same destination as an earlier source in this run; renamed")
    reserved.add(nkey(os.path.join(a_dir, al_dir, fname)))
    dest = os.path.join(al_path, fname)
    if tree.has_file(al_path, fname):
        status = "SKIP-EXISTS"
    else:
        tree.names(al_path).add(fname)
    r["status"], r["dest"], r["note"] = status, dest, "; ".join(notes)
    return r


# --------------------------------------------------------------------- apply
def _guard(path, root):
    assert APPLY, "write attempted in dry-run"
    rp = os.path.realpath(path)
    assert os.path.commonpath([rp, os.path.realpath(root)]) == os.path.realpath(root), path


def ensure_dirs(path, root):
    """mkdir missing components of directory `path` below root (no-op if present)."""
    _guard(path, root)
    rel = os.path.relpath(path, root)
    cur = root
    for part in rel.split(os.sep):
        cur = os.path.join(cur, part)
        if not os.path.isdir(cur):
            try:
                os.mkdir(cur)
            except FileExistsError:
                pass


def fresh_exists(d, fname):
    k = nkey(fname)
    try:
        return any(nkey(n) == k for n in os.listdir(d))
    except FileNotFoundError:
        return False


def sha_file(path):
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
            n += len(b)
    return h.hexdigest(), n


class Part:
    """Tracks the single in-flight .part file so it can be removed on abort."""
    current = None


def copy_one(src, dest, root):
    """Returns (status, note). status COPIED | SKIP-EXISTS | FAILED."""
    d, fname = os.path.split(dest)
    ensure_dirs(d, root)
    _guard(dest, root)
    part = dest + ".part"
    # stale .part with exactly our planned name (positively ours): remove it
    pname = fname + ".part"
    for n in os.listdir(d):
        if n == pname:
            os.unlink(os.path.join(d, n))
    if fresh_exists(d, fname):
        return "SKIP-EXISTS", "appeared since planning"
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    Part.current = part
    renamed = False
    try:
        h = hashlib.sha256()
        total = 0
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            while True:
                b = inp.read(CHUNK)
                if not b:
                    break
                h.update(b)
                out.write(b)
                total += len(b)
            out.flush()
            try:
                os.fsync(out.fileno())
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOTTY):
                    raise
        if total != os.path.getsize(src):
            return "FAILED", "source size changed while copying"
        dh, dn = sha_file(part)
        if dn != total or dh != h.hexdigest():
            return "FAILED", "verification mismatch (size %d vs %d)" % (dn, total)
        if fresh_exists(d, fname):
            return "SKIP-EXISTS", "appeared before rename"
        os.rename(part, dest)
        renamed = True
        return "COPIED", "sha256=" + dh[:16]
    except OSError as e:
        return "FAILED", "%s: %s" % (type(e).__name__, e)
    finally:
        if not renamed and os.path.exists(part):
            try:
                os.unlink(part)          # our own .part only
            except OSError:
                pass
        Part.current = None


# ---------------------------------------------------------------------- main
COLS = ["source", "status", "dest", "artist", "album", "title", "size", "note"]


def write_csv(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main():
    global APPLY
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--list", required=True, help="only_on_ipod.csv (needs a 'path' column)")
    ap.add_argument("--dest", required=True, help="music share root, e.g. /Volumes/music")
    ap.add_argument("--apply", action="store_true", help="actually copy (default: dry run)")
    ap.add_argument("--log", help="report folder (default reports/copy-to-server-<ts>)")
    args = ap.parse_args()
    APPLY = args.apply

    dest_root = os.path.abspath(args.dest)
    if not os.path.isdir(dest_root):
        sys.exit("--dest is not a directory: %s" % dest_root)
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    proj = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    outdir = os.path.abspath(args.log or os.path.join(proj, "reports", "copy-to-server-" + ts))
    if os.path.realpath(outdir).startswith("/Volumes") or \
            os.path.commonpath([os.path.realpath(outdir), os.path.realpath(dest_root)]) == os.path.realpath(dest_root):
        sys.exit("refusing to write reports under /Volumes or inside --dest: %s" % outdir)
    os.makedirs(outdir, exist_ok=True)   # reports folder only (guarded above)

    with open(args.list, newline="", encoding="utf-8") as f:
        paths = [r["path"] for r in csv.DictReader(f) if r.get("path")]
    print("%d rows in list; dest=%s; mode=%s" % (len(paths), dest_root, "APPLY" if APPLY else "DRY RUN"),
          file=sys.stderr)

    tree = DestTree(dest_root)
    reserved, seen = set(), set()
    plan = []
    t0 = time.time()
    for i, p in enumerate(paths, 1):
        plan.append(plan_row(p, tree, dest_root, reserved, seen))
        if i % 100 == 0:
            print("  planned %d/%d" % (i, len(paths)), file=sys.stderr)
    write_csv(os.path.join(outdir, "plan.csv"), plan, COLS)

    # ---- apply
    results = plan
    touched = set()
    interrupted = False
    if APPLY:
        results = []
        done_bytes, t1, n_copy = 0, time.time(), 0
        resf = open(os.path.join(outdir, "result.csv"), "w", newline="", encoding="utf-8")
        w = csv.DictWriter(resf, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        todo = [r for r in plan if r["status"] in ("COPY", "CONFLICT")]
        try:
            for r in plan:
                r = dict(r)
                if r["status"] in ("COPY", "CONFLICT"):
                    planned = r["status"]
                    st, note = copy_one(r["source"], r["dest"], dest_root)
                    touched.add(os.path.dirname(r["dest"]))
                    touched.add(os.path.dirname(os.path.dirname(r["dest"])))
                    if st == "COPIED":
                        done_bytes += r["size"]
                        n_copy += 1
                        r["note"] = (r["note"] + "; " if r["note"] else "") + note
                        if planned == "CONFLICT":
                            r["note"] += "; (was CONFLICT)"
                    else:
                        r["note"] = (r["note"] + "; " if r["note"] else "") + note
                    r["status"] = st
                    if n_copy and n_copy % 25 == 0 and st == "COPIED":
                        el = max(time.time() - t1, 1e-6)
                        print("  copied %d/%d  %.0f MB  %.1f MB/s" % (
                            n_copy, len(todo), done_bytes / 1e6, done_bytes / 1e6 / el), file=sys.stderr)
                results.append(r)
                w.writerow(r)
                resf.flush()
        except KeyboardInterrupt:
            interrupted = True
            if Part.current and os.path.exists(Part.current):
                try:
                    os.unlink(Part.current)
                except OSError:
                    pass
            print("\nInterrupted; stray .part removed. Re-run --apply to resume.", file=sys.stderr)
        finally:
            resf.close()

    # ---- AppleDouble check
    apple = []
    for d in sorted(touched):
        try:
            apple += [os.path.join(d, n) for n in os.listdir(d) if n.startswith("._")]
        except OSError:
            pass

    # ---- summary
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    main_set = ("COPIED",) if APPLY else ("COPY", "CONFLICT")
    nbytes = sum(int(r["size"]) for r in results if r["status"] in main_set)
    nfiles = sum(1 for r in results if r["status"] in main_set)
    reuse = [r for r in results if "reuse" in r["note"]]
    confl = [r for r in plan if r["status"] == "CONFLICT" or "(was CONFLICT)" in r["note"]]
    lines = ["# copy_to_server %s" % ("APPLY" if APPLY else "DRY RUN"),
             "", "- list: %s" % args.list, "- dest: %s" % dest_root, "- time: %s" % ts, ""]
    lines.append("%s: %d files, %.2f GB" % ("Copied" if APPLY else "Would copy", nfiles, nbytes / 1e9))
    lines += ["", "## Status counts"] + ["- %s: %d" % kv for kv in sorted(counts.items())]
    if interrupted:
        lines += ["", "**INTERRUPTED** - re-run with --apply to resume."]
    lines += ["", "## Folder reuse (%d rows)" % len(reuse)]
    seen_n = set()
    for r in reuse:
        nt = re.sub(r"; (sha256=\w+|\(was CONFLICT\))", "", r["note"])
        if nt not in seen_n and len(seen_n) < 60:
            seen_n.add(nt)
            lines.append("- %s  <-  %s - %s" % (nt, r["artist"], r["album"]))
    lines += ["", "## Conflicts (%d)" % len(confl)] + ["- %s -> %s" % (r["source"], r["dest"]) for r in confl]
    if APPLY:
        lines += ["", "## ._ files in touched folders (%d)" % len(apple)] + ["- " + a for a in apple]
        bad = [r for r in results if r["status"] == "FAILED"]
        lines += ["", "## FAILED (%d)" % len(bad)] + ["- %s: %s" % (r["source"], r["note"]) for r in bad]
    with open(os.path.join(outdir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print("\n".join(lines), file=sys.stderr)
    print("reports: %s" % outdir)
    if APPLY and any(r["status"] == "FAILED" for r in results):
        sys.exit(2)
    if interrupted:
        sys.exit(130)


if __name__ == "__main__":
    main()

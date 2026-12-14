#!/usr/bin/env python3
"""ADD-ONLY lyrics fetcher: creates `<song>.lrc` beside songs on the iPod and/or the Navidrome share.

Usage:
  tools/.venv/bin/python tools/fetch_lyrics.py                 # dry run (default)
  tools/.venv/bin/python tools/fetch_lyrics.py --apply         # write the .lrc files
  tools/.venv/bin/python tools/fetch_lyrics.py --no-ipod --server /Volumes/music --limit 25
Options: [--ipod "/Volumes/EVAN'S IPOD"] [--server /Volumes/music] [--no-ipod] [--no-server]
         [--plain] [--limit N] [--wait 120] [--out <reports parent>]

How it works
  1. waits for the enabled mounts (iPod is recognised by <ipod>/.rockbox)
  2. scans songs with tools/library_report.py (tags only, read-only)
  3. one LRCLIB lookup per DISTINCT song (library_report's match key + duration
     within 3 s, so the iPod copy and the server copy share one lookup)
       GET /api/get?artist_name&track_name&album_name&duration
       404 -> GET /api/search?track_name&artist_name (duration within 2 s,
       prefer syncedLyrics); then the same again with a cleaned title
       (no "(feat. ...)" / " - Remaster ..."). Main artist only.
  4. results are cached in reports/lyrics-cache.json (not_found retried after 30 days)
  5. plan: same folder, same base name, `.lrc`; skipped if any .lrc of that name exists
     (case-insensitive). Synced lyrics only, plus plain ones with --plain.
  6. --apply writes: O_EXCL `<dest>.part`, fsync, re-check, rename, verify size.

SAFETY: never modifies or deletes songs or existing .lrc files. Creates new .lrc files and
its own `.part` temp files only. On the SERVER it also removes the `._<name>.lrc` /
`._<name>.lrc.part` AppleDouble files (exactly 4096 bytes, magic 00 05 16 07) that macOS
created beside the files this run wrote. Lyrics text is never printed or put in reports
(it only lives in the cache and in the .lrc files). Exit status is non-zero on failures.
"""
import argparse
import datetime as dt
import errno
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copy_to_server as cts          # noqa: E402
import ipod_sync as isync             # noqa: E402  (mount-name helpers, AppleDouble cleanup)
import library_report as lr           # noqa: E402

API = "https://lrclib.net/api"
USER_AGENT = "ipod-ui-lyrics/1.0"
MIN_INTERVAL = 0.26          # <= 4 requests/s
TIMEOUT = 15
TRIES = 3
DUR_TOL_LRCLIB = 2.0
NOT_FOUND_RETRY_DAYS = 30
PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLASSES = ("synced", "plain", "instrumental", "not_found", "error")

_last_request = [0.0]


# ------------------------------------------------------------------- HTTP
class HttpError(Exception):
    pass


def http_get_json(path, params):
    """GET -> (status, parsed JSON | None). 404 returns (404, None). Retries 429/5xx/timeouts."""
    url = "%s/%s?%s" % (API, path, urllib.parse.urlencode(params))
    last = None
    for attempt in range(TRIES):
        wait = _last_request[0] + MIN_INTERVAL - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_request[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 404, None
            last = "HTTP %d" % e.code
            if e.code != 429 and e.code < 500:
                break                     # 4xx other than 429: no point retrying
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last = type(e).__name__
        if attempt < TRIES - 1:
            time.sleep(2 ** (attempt + 1))
    raise HttpError(last or "failed")


# ------------------------------------------------------------ name cleaning
_FEAT_BR = re.compile(r"\s*[\(\[]\s*(?:feat|ft|featuring)\b\.?[^\)\]]*[\)\]]", re.I)
_FEAT_TAIL = re.compile(r"\s+(?:feat|ft|featuring)\b\.?\s.*$", re.I)
_REMASTER_SUFFIX = re.compile(r"\s+-\s+[^-]*\b(?:remaster(?:ed)?|re-?master)\b[^-]*$", re.I)
_REMASTER_BR = re.compile(r"\s*[\(\[][^\)\]]*\b(?:remaster(?:ed)?|re-?master)\b[^\)\]]*[\)\]]", re.I)


def main_artist_name(rec):
    a = rec.get("artist") or rec.get("albumartist") or ""
    a = lr.FEAT_ARTIST.sub("", a)
    a = lr.MULTI_ARTIST.split(a, maxsplit=1)[0]
    return a.strip()


def clean_title(t):
    s = _FEAT_BR.sub("", t)
    s = _REMASTER_BR.sub("", s)
    s = _REMASTER_SUFFIX.sub("", s)
    s = _FEAT_TAIL.sub("", s)
    return s.strip()


# -------------------------------------------------------------- LRCLIB lookup
def classify(item):
    """LRCLIB record -> (class, synced, plain)."""
    synced = (item.get("syncedLyrics") or "").strip()
    plain = (item.get("plainLyrics") or "").strip()
    if item.get("instrumental"):
        return "instrumental", "", ""
    if synced:
        return "synced", item["syncedLyrics"], plain and item.get("plainLyrics") or ""
    if plain:
        return "plain", "", item["plainLyrics"]
    return "not_found", "", ""


def _dur_ok(item, duration):
    d = item.get("duration")
    return isinstance(d, (int, float)) and abs(d - duration) <= DUR_TOL_LRCLIB


def lookup(artist, title, album, duration):
    """Returns dict(cls, synced, plain, queries). Raises HttpError if a request kept failing."""
    titles = [title]
    ct = clean_title(title)
    if ct and ct != title:
        titles.append(ct)
    queries = 0
    for t in titles:
        params = dict(artist_name=artist, track_name=t, duration=int(round(duration)))
        if album:
            params["album_name"] = album
        st, item = http_get_json("get", params)
        queries += 1
        if st == 200 and isinstance(item, dict):
            cls, syn, pl = classify(item)
            if cls != "not_found":
                return dict(cls=cls, synced=syn, plain=pl, queries=queries)
        st, items = http_get_json("search", dict(track_name=t, artist_name=artist))
        queries += 1
        if st == 200 and isinstance(items, list):
            cands = [i for i in items if isinstance(i, dict) and _dur_ok(i, duration)]
            cands.sort(key=lambda i: (0 if (i.get("syncedLyrics") or "").strip() else 1,
                                      abs(i["duration"] - duration)))
            for i in cands:
                cls, syn, pl = classify(i)
                if cls != "not_found":
                    return dict(cls=cls, synced=syn, plain=pl, queries=queries)
    return dict(cls="not_found", synced="", plain="", queries=queries)


# ---------------------------------------------------------------------- cache
class Cache:
    def __init__(self, path):
        self.path = path
        self.data = {}
        self.dirty = 0
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (FileNotFoundError, ValueError):
            pass

    def get(self, key):
        e = self.data.get(key)
        if not e:
            return None
        if e["cls"] == "not_found":
            try:
                age = (dt.date.today() - dt.date.fromisoformat(e["date"])).days
            except (KeyError, ValueError):
                return None
            if age > NOT_FOUND_RETRY_DAYS:
                return None
        return e

    def put(self, key, res):
        self.data[key] = dict(cls=res["cls"], synced=res["synced"], plain=res["plain"],
                              date=dt.date.today().isoformat())
        self.dirty += 1
        if self.dirty >= 10:
            self.save()

    def save(self):
        if not self.dirty:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.replace(tmp, self.path)
        self.dirty = 0


# ------------------------------------------------------------------- mounts
def wait_for_sides(ipod, server, seconds):
    deadline = time.time() + seconds
    announced = False
    while True:
        miss = []
        if ipod and not os.path.isdir(os.path.join(ipod, ".rockbox")):
            miss.append("iPod (no %s)" % os.path.join(ipod, ".rockbox"))
        if server and not os.path.isdir(server):
            miss.append("music share (%s is not a directory)" % server)
        if not miss:
            return
        if time.time() >= deadline:
            sys.exit("ERROR: not mounted after %ds: %s. Nothing was done." % (seconds, "; ".join(miss)))
        if not announced:
            print("Waiting up to %ds for: %s" % (seconds, "; ".join(miss)), file=sys.stderr)
            announced = True
        time.sleep(2)


# ----------------------------------------------------------------- planning
def distinct_songs(recs):
    """[(cache_key, [records])] - one entry per distinct song (key + duration within 3 s)."""
    out = []
    for key, items in lr.cluster([r for r in recs if r["key"]]):
        d = int(round(items[0]["duration"]))
        out.append(("%s|%d" % (key, d), items))
    out.sort(key=lambda x: x[0])
    return out


def sample(songs, limit):
    if not limit or limit >= len(songs):
        return songs
    step = len(songs) / float(limit)
    return [songs[int(i * step)] for i in range(limit)]


def build_plan(songs, results, plain_ok):
    """Rows: side, song, lrc, cls, status (WRITE / SKIP-EXISTS / SKIP-NO-LYRICS / SKIP-PLAIN)."""
    rows, reserved = [], set()
    dir_names = {}
    for ck, recs in songs:
        res = results.get(ck)
        cls = res["cls"] if res else "error"
        for r in recs:
            lrc = os.path.splitext(r["path"])[0] + ".lrc"
            d, fn = os.path.split(lrc)
            row = dict(side=r["side"], song=r["path"], lrc=lrc, cls=cls, status="WRITE", key=ck)
            if cls == "synced" or (cls == "plain" and plain_ok):
                if d not in dir_names:
                    try:
                        dir_names[d] = {cts.nkey(n) for n in os.listdir(d)}
                    except OSError:
                        dir_names[d] = set()
                k = cts.nkey(fn)
                if k in dir_names[d] or (d, k) in reserved:
                    row["status"] = "SKIP-EXISTS"
                else:
                    reserved.add((d, k))
            elif cls == "plain":
                row["status"] = "SKIP-PLAIN"
            else:
                row["status"] = "SKIP-NO-LYRICS"
            rows.append(row)
    return rows


# ------------------------------------------------------------------- writing
def write_lrc(dest, text, root):
    """Create `dest` (never overwrites). Returns (status, note)."""
    d, fname = os.path.split(dest)
    cts._guard(dest, root)                      # asserts APPLY and path under root
    data = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    part = dest + ".part"
    pname = fname + ".part"
    if cts.nkey(pname) in {cts.nkey(n) for n in os.listdir(d)} and os.path.exists(part):
        os.unlink(part)                          # stale .part with exactly our name
    if cts.fresh_exists(d, fname):
        return "SKIP-EXISTS", "appeared since planning"
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    renamed = False
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            try:
                os.fsync(out.fileno())
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOTTY):
                    raise
        if os.path.getsize(part) != len(data):
            return "FAILED", "size mismatch on .part"
        if cts.fresh_exists(d, fname):
            return "SKIP-EXISTS", "appeared before rename"
        os.rename(part, dest)
        renamed = True
        if os.path.getsize(dest) != len(data):
            return "FAILED", "size mismatch after rename"
        return "WRITTEN", "%d bytes" % len(data)
    except OSError as e:
        return "FAILED", "%s: %s" % (type(e).__name__, e)
    finally:
        if not renamed and os.path.exists(part):
            try:
                os.unlink(part)                  # our own .part only
            except OSError:
                pass


def count_by(rows, *keys):
    c = {}
    for r in rows:
        k = tuple(r[x] for x in keys)
        c[k] = c.get(k, 0) + 1
    return c


# ----------------------------------------------------------------------- run
def run(ipod=None, server=None, apply=False, plain=False, limit=0, wait=120, out=None,
        cache_path=None, durations=None, lookup_fn=None, quiet=False):
    """Importable entry point (used by ipod_sync --lyrics). Returns dict(rc, outdir, ...).
    `durations`: optional {file basename: seconds} test hook overriding tag durations."""
    cts.APPLY = apply
    lookup_fn = lookup_fn or lookup
    roots = {}
    if ipod:
        roots["ipod"] = os.path.abspath(ipod)
    if server:
        roots["navidrome"] = os.path.abspath(server)
    if not roots:
        sys.exit("ERROR: both sides disabled.")
    wait_for_sides(roots.get("ipod"), roots.get("navidrome"), wait)

    out_parent = os.path.abspath(out) if out else os.path.join(PROJ, "reports")
    if os.path.realpath(out_parent).startswith("/Volumes"):
        sys.exit("ERROR: refusing to write reports under /Volumes.")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(out_parent, "lyrics-" + stamp)
    cache = Cache(cache_path or os.path.join(out_parent, "lyrics-cache.json"))

    recs = []
    for side, root in roots.items():
        recs += lr.scan(root, side)
    if durations:
        for r in recs:
            if os.path.basename(r["path"]) in durations:
                r["duration"] = float(durations[os.path.basename(r["path"])])
    untagged = [r for r in recs if not r["key"]]
    songs = sample(distinct_songs(recs), limit)

    results, errors, queried, cached, nq = {}, 0, 0, 0, 0
    for i, (ck, items) in enumerate(songs, 1):
        e = cache.get(ck)
        if e:
            results[ck] = e
            cached += 1
            continue
        r0 = items[0]
        try:
            res = lookup_fn(main_artist_name(r0), r0["title"], r0["album"], items[0]["duration"])
        except HttpError:
            errors += 1
            results[ck] = dict(cls="error", synced="", plain="")
            continue
        nq += res.get("queries", 0)
        queried += 1
        cache.put(ck, res)
        results[ck] = res
        if not quiet and queried % 10 == 0:
            print("  [lyrics] looked up %d (of %d songs)" % (queried, len(songs)), file=sys.stderr)
    cache.save()

    plan = build_plan(songs, results, plain)
    cls_songs = count_by([dict(cls=results[ck]["cls"]) for ck, _ in songs], "cls")
    todo = [r for r in plan if r["status"] == "WRITE"]

    os.makedirs(outdir, exist_ok=True)
    cols = ["side", "song", "lrc", "cls", "status"]
    cts.write_csv(os.path.join(outdir, "plan.csv"), plan, cols)

    result_rows = plan
    failed = []
    interrupted = False
    if apply:
        result_rows = []
        removed = []
        try:
            for r in plan:
                r = dict(r)
                if r["status"] == "WRITE":
                    root = roots[r["side"]]
                    res = results[r["key"]]
                    text = res["synced"] if res["cls"] == "synced" else res["plain"]
                    st, note = write_lrc(r["lrc"], text, root)
                    r["status"] = st
                    if st == "FAILED":
                        failed.append(r)
                    if r["side"] == "navidrome":
                        fn = os.path.basename(r["lrc"])
                        removed += isync.clean_appledouble(root, os.path.dirname(r["lrc"]), [fn, fn + ".part"])
                result_rows.append(r)
        except KeyboardInterrupt:
            interrupted = True
        cts.write_csv(os.path.join(outdir, "result.csv"), result_rows, cols)

    L = ["# fetch_lyrics %s" % ("APPLY" if apply else "DRY RUN"), ""]
    L.append("Sides: %s. Distinct songs looked up: %d (%d from cache, %d queried, %d HTTP requests, %d errors)." % (
        ", ".join(roots), len(songs), cached, queried, nq, errors))
    L.append("Songs without usable tags (skipped): %d" % len(untagged))
    L.append("")
    L.append("Result classes (distinct songs): " + ", ".join(
        "%s %d" % (c, cls_songs.get((c,), 0)) for c in CLASSES))
    for side in roots:
        rs = [r for r in result_rows if r["side"] == side]
        L.append("%s files: %s" % (side, ", ".join("%s %d" % (k[0], v) for k, v in sorted(count_by(rs, "status").items())) or "none"))
    n_write = len([r for r in result_rows if r["status"] == ("WRITTEN" if apply else "WRITE")])
    L.append("")
    L.append("%s: %d .lrc files" % ("Written" if apply else "Would write", n_write))
    if apply:
        L.append("AppleDouble ._ files removed on server: %d" % len(removed))
    L.append("FAILED: %d" % len(failed))
    for r in failed:
        L.append("  - %s" % r["lrc"])
    if interrupted:
        L.append("INTERRUPTED - re-run to resume (cache keeps lookups).")
    with open(os.path.join(outdir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))
    print("report folder: %s" % outdir)
    rc = 130 if interrupted else (2 if failed or errors else 0)
    return dict(rc=rc, outdir=outdir, classes=cls_songs, plan=plan, result=result_rows,
                songs=len(songs), errors=errors)


def main():
    ap = argparse.ArgumentParser(description="Add-only LRCLIB lyrics fetcher (dry run unless --apply)")
    ap.add_argument("--ipod", default="/Volumes/EVAN'S IPOD")
    ap.add_argument("--server", default="/Volumes/music")
    ap.add_argument("--no-ipod", action="store_true")
    ap.add_argument("--no-server", action="store_true")
    ap.add_argument("--apply", action="store_true", help="really write .lrc files (default: dry run)")
    ap.add_argument("--plain", action="store_true", help="also write unsynced (plain) lyrics")
    ap.add_argument("--limit", type=int, default=0, help="only look up an evenly spaced sample of N songs")
    ap.add_argument("--wait", type=int, default=120, help="seconds to wait for mounts (default 120)")
    ap.add_argument("--out", help="parent folder for reports/cache (default <project>/reports)")
    ap.add_argument("--test-durations", help="JSON {file basename: seconds} overriding tag durations (tests)")
    a = ap.parse_args()
    dur = None
    if a.test_durations:
        with open(a.test_durations, encoding="utf-8") as f:
            dur = json.load(f)
    res = run(None if a.no_ipod else a.ipod, None if a.no_server else a.server, a.apply, a.plain,
              a.limit, a.wait, a.out, durations=dur)
    sys.exit(res["rc"])


if __name__ == "__main__":
    main()

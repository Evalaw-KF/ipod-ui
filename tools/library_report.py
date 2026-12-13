#!/usr/bin/env python3
"""Read-only music library comparison: iPod (Rockbox, FAT32) vs Navidrome share.

Usage:
  tools/.venv/bin/python tools/library_report.py \
      --ipod "/Volumes/EVAN'S IPOD" --navidrome /Volumes/music [--out reports/]

SAFETY: this script only ever reads audio tags (mutagen opens files 'rb').
The only things it writes are the report files inside the --out folder
(refused if that folder is under /Volumes). Nothing is deleted or moved;
the "could remove" duplicate list is a suggestion in the report only.

HOW SONGS ARE MATCHED
  key = (normalised artist, normalised title)
  - artist falls back to albumartist when missing
  - normalisation: NFKC, lowercase, dashes/quotes unified, "&" -> "and",
    "feat./ft./featuring ..." removed, remaster/explicit/clean/mono/stereo/
    deluxe noise removed (only when the bracket/suffix holds nothing else),
    punctuation -> spaces, leading "the " dropped. Words like remix, live,
    acoustic, radio edit, extended, demo, instrumental are KEPT (different
    recordings).
  - two files are the same song if keys are equal AND durations differ <= 3 s.
    Same key but duration differs > 3 s is a "near miss" for a human to judge.
"""
import argparse
import csv
import datetime as dt
import os
import re
import sys
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

try:
    import mutagen
except ImportError:
    sys.exit("mutagen not found. Run with tools/.venv/bin/python (see header).")

AUDIO_EXT = {".flac", ".mp3", ".m4a", ".aac", ".alac", ".mp4", ".ogg", ".oga",
             ".opus", ".wav", ".aif", ".aiff", ".wma"}
LOSSLESS_CODECS = {"flac", "alac", "wav", "aiff", "pcm"}
DUR_TOL = 3.0
IPOD_SKIP_DIRS = {".rockbox", "system volume information"}

# ---------------------------------------------------------------- normalising
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−﹘﹣－"), "-")
_QUOTES = dict.fromkeys(map(ord, "‘’‚‛′´`ʼ"), "'")
_QUOTES.update(dict.fromkeys(map(ord, "“”„‟″"), '"'))
NOISE = re.compile(r"\b(remaster(ed)?|re-?master|explicit|clean|mono|stereo|deluxe)\b")
KEEP = re.compile(r"\b(remix|mix|edit|live|acoustic|extended|demo|instrumental|"
                  r"dub|cover|session|unplugged|rework|bootleg|vip|radio|club|a cappella|acapella)\b")
BRACKET = re.compile(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]")
FEAT_BRACKET = re.compile(r"[\(\[]\s*(?:feat|ft|featuring)\b\.?[^\)\]]*[\)\]]")
FEAT_TAIL = re.compile(r"\s+(?:feat|ft|featuring)\b\.?\s.*$")
FEAT_ARTIST = re.compile(r"\s+(?:feat|ft|featuring)\b\.?\s.*$")


def _base(s):
    s = unicodedata.normalize("NFKC", s or "").translate(_DASHES).translate(_QUOTES)
    return s.lower().strip()


def _strip_noise_groups(s):
    def repl(m):
        inner = m.group(1)
        if NOISE.search(inner) and not KEEP.search(inner):
            return " "
        return m.group(0)
    s = BRACKET.sub(repl, s)
    # " - 2011 Remaster" style suffix
    m = re.search(r"\s-\s([^-]*)$", s)
    if m and NOISE.search(m.group(1)) and not KEEP.search(m.group(1)):
        s = s[:m.start()]
    return s


def _squash(s):
    s = s.replace("&", " and ")
    s = re.sub(r"[^\w]+", " ", s, flags=re.UNICODE).replace("_", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def norm_title(t):
    s = _base(t)
    s = FEAT_BRACKET.sub(" ", s)
    s = _strip_noise_groups(s)
    s = FEAT_TAIL.sub("", s)
    return _squash(s)


# Separators between several credited artists. Only the first (main) artist
# is used for matching: Navidrome writes "Benny Benassi; Gary Go" where an
# iTunes file says "Benny Benassi" or "Benny Benassi & Gary Go". Title and
# duration must still match, so this rarely merges different songs.
MULTI_ARTIST = re.compile(r"\s*(?:;|/|,|\s&\s|\sx\s|\svs\.?\s|\swith\s)\s*")


def norm_artist(a):
    s = _base(a)
    s = FEAT_BRACKET.sub(" ", s)
    s = FEAT_ARTIST.sub("", s)
    s = MULTI_ARTIST.split(s, maxsplit=1)[0]
    s = _squash(s)
    if s.startswith("the "):
        s = s[4:]
    return s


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
            return str(getattr(v, "text", [v])[0] if hasattr(v, "text") else v).strip()
    return ""


def _track_num(s):
    m = re.match(r"\s*(\d+)", s or "")
    return int(m.group(1)) if m else ""


def read_file(path, root, side):
    rel = os.path.relpath(path, root)
    rec = dict(side=side, path=path, relpath=rel, artist="", albumartist="", album="",
               title="", track="", duration=0.0, codec="", bitrate=0, size=0,
               error="", key="")
    try:
        rec["size"] = os.path.getsize(path)
        audio = mutagen.File(path, easy=True)
        if audio is None:
            audio = mutagen.File(path)
        if audio is None:
            rec["error"] = "unrecognised format"
            return rec
        t = audio.tags
        rec["artist"] = _first(t, "artist", "TPE1", "Author")
        rec["albumartist"] = _first(t, "albumartist", "TPE2", "WM/AlbumArtist", "aART")
        rec["album"] = _first(t, "album", "TALB", "WM/AlbumTitle")
        rec["title"] = _first(t, "title", "TIT2", "Title")
        rec["track"] = _track_num(_first(t, "tracknumber", "TRCK", "WM/TrackNumber"))
        info = audio.info
        rec["duration"] = round(float(getattr(info, "length", 0) or 0), 2)
        codec = type(audio).__name__.lower()
        codec = {"easyid3": "mp3", "mp3": "mp3", "easymp4": "m4a", "mp4": "m4a", "flac": "flac",
                 "oggvorbis": "ogg", "oggopus": "opus", "asf": "wma", "wave": "wav",
                 "aiff": "aiff", "aac": "aac"}.get(codec, codec)
        if codec == "m4a" and "alac" in str(getattr(info, "codec", "")).lower():
            codec = "alac"
        rec["codec"] = codec
        br = int(getattr(info, "bitrate", 0) or 0)
        if not br and rec["duration"]:
            br = int(rec["size"] * 8 / rec["duration"])
        rec["bitrate"] = br // 1000
        if not rec["duration"]:
            rec["error"] = "no duration"
        a = rec["artist"] or rec["albumartist"]
        if not rec["title"]:
            rec["error"] = rec["error"] or "no title tag"
        elif not a:
            rec["error"] = "no artist/albumartist tag"
        else:
            rec["key"] = norm_artist(a) + " | " + norm_title(rec["title"])
    except Exception as e:  # never crash on one bad file
        rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:120])
    return rec


# ------------------------------------------------------------------ scanning
def list_audio(root, is_ipod):
    out = []
    for dp, dns, fns in os.walk(root):
        keep = []
        for d in dns:
            if d.startswith("."):
                continue
            if is_ipod and d.lower() in IPOD_SKIP_DIRS:
                continue
            keep.append(d)
        dns[:] = sorted(keep)
        for f in sorted(fns):
            if f.startswith("._") or f.startswith("."):
                continue
            if os.path.splitext(f)[1].lower() in AUDIO_EXT:
                out.append(os.path.join(dp, f))
    return out


def scan(root, side):
    paths = list_audio(root, side == "ipod")
    n = len(paths)
    print("[%s] %d audio files found under %s" % (side, n, root), file=sys.stderr)
    t0 = time.time()
    res = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for i, rec in enumerate(ex.map(lambda p: read_file(p, root, side), paths), 1):
            res.append(rec)
            if i % 100 == 0 or i == n:
                print("[%s] %d/%d tags read (%.0fs)" % (side, i, n, time.time() - t0), file=sys.stderr)
    for r in res:
        top = r["relpath"].split(os.sep)[0]
        r["group"] = top if side == "ipod" and os.sep in r["relpath"] else ("(root)" if side == "ipod" else "")
    return res


# ------------------------------------------------------------------ matching
def cluster(recs):
    """Group records by key, then split each key into duration clusters (<=3s from cluster start)."""
    by_key = defaultdict(list)
    for r in recs:
        by_key[r["key"]].append(r)
    clusters = []
    for key, items in by_key.items():
        items.sort(key=lambda r: r["duration"])
        cur = []
        for r in items:
            if cur and r["duration"] - cur[0]["duration"] > DUR_TOL:
                clusters.append((key, cur))
                cur = []
            cur.append(r)
        clusters.append((key, cur))
    return clusters


def rank_key(r):
    lossless = 1 if r["codec"] in LOSSLESS_CODECS else 0
    in_music = 1 if r.get("group") == "Music" else 0
    return (lossless, r["bitrate"], in_music, r["size"])


def human(n):
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return "%.1f %s" % (n, u) if u != "B" else "%d B" % n
        n /= 1024


FIELDS = ["side", "group", "artist", "albumartist", "album", "title", "track", "duration",
          "codec", "bitrate", "size", "path"]


def write_csv(path, rows, fields, extra=None):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(fields)
        for r in rows:
            w.writerow([r.get(k, "") for k in fields])


def md_table(rows, cols, limit=300):
    if not rows:
        return "_none_\n"
    lines = ["| " + " | ".join(c[0] for c in cols) + " |", "|" + "---|" * len(cols)]
    for r in rows[:limit]:
        lines.append("| " + " | ".join(str(c[1](r)).replace("|", "\\|") for c in cols) + " |")
    if len(rows) > limit:
        lines.append("\n_...%d more rows, see the CSV._" % (len(rows) - limit))
    return "\n".join(lines) + "\n"


def side_stats(recs):
    codecs = defaultdict(int)
    groups = defaultdict(lambda: [0, 0])
    for r in recs:
        codecs[r["codec"] or "?"] += 1
        g = r.get("group") or "(all)"
        groups[g][0] += 1
        groups[g][1] += r["size"]
    return codecs, groups


def run_report(ipod_path, navi_path, out_dir=None):
    """Scan + match + write the report folder. Returns a dict with outdir and the
    record lists (ipod, navi, only_ipod, only_navi, both, dup_rows, bad).
    Importable by other tools (tools/ipod_sync.py)."""
    proj = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_parent = os.path.abspath(out_dir) if out_dir else os.path.join(proj, "reports")
    if os.path.realpath(out_parent).startswith("/Volumes"):
        sys.exit("ERROR: refusing to write reports under /Volumes.")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(out_parent, "library-report-" + stamp)
    t_start = time.time()

    ipod = scan(ipod_path, "ipod") if ipod_path else []
    navi = scan(navi_path, "navidrome") if navi_path else []
    elapsed = time.time() - t_start

    os.makedirs(outdir, exist_ok=True)  # only write location (besides files inside it)

    bad = [r for r in ipod + navi if not r["key"]]
    good_i = [r for r in ipod if r["key"]]
    good_n = [r for r in navi if r["key"]]

    # duplicates on iPod
    dup_rows, dup_groups, freed = [], 0, 0
    for key, items in cluster(good_i):
        if len(items) < 2:
            continue
        dup_groups += 1
        ranked = sorted(items, key=rank_key, reverse=True)
        for i, r in enumerate(ranked):
            row = dict(r)
            row["dup_group"] = dup_groups
            row["suggestion"] = "KEEP" if i == 0 else "could remove"
            if i:
                freed += r["size"]
            dup_rows.append(row)

    # iPod <-> Navidrome
    navi_by_key = defaultdict(list)
    for r in good_n:
        navi_by_key[r["key"]].append(r)
    ipod_by_key = defaultdict(list)
    for r in good_i:
        ipod_by_key[r["key"]].append(r)

    def has_match(r, other):
        return any(abs(o["duration"] - r["duration"]) <= DUR_TOL for o in other.get(r["key"], []))

    only_ipod, both, only_navi, near = [], [], [], []
    if ipod and navi:
        for r in good_i:
            if has_match(r, navi_by_key):
                both.append(r)
            else:
                row = dict(r)
                if r["key"] in navi_by_key:
                    row["near_miss"] = "yes"
                    for o in navi_by_key[r["key"]]:
                        near.append(dict(key=r["key"], ipod_path=r["path"], ipod_duration=r["duration"],
                                         navidrome_path=o["path"], navidrome_duration=o["duration"],
                                         diff=round(abs(o["duration"] - r["duration"]), 1)))
                only_ipod.append(row)
        for r in good_n:
            if not has_match(r, ipod_by_key):
                row = dict(r)
                if r["key"] in ipod_by_key:
                    row["near_miss"] = "yes"
                only_navi.append(row)
    only_ipod.sort(key=lambda r: (r["artist"].lower(), r["album"].lower(), r["track"] or 0))
    only_navi.sort(key=lambda r: (r["artist"].lower(), r["album"].lower(), r["track"] or 0))

    # CSVs
    write_csv(os.path.join(outdir, "all_files.csv"), ipod + navi, FIELDS + ["key", "error"])
    write_csv(os.path.join(outdir, "unreadable_untagged.csv"), bad, FIELDS + ["error"])
    if ipod:
        write_csv(os.path.join(outdir, "ipod_duplicates.csv"), dup_rows,
                  ["dup_group", "suggestion"] + FIELDS)
    if ipod and navi:
        write_csv(os.path.join(outdir, "only_on_ipod.csv"), only_ipod, FIELDS + ["near_miss"])
        write_csv(os.path.join(outdir, "only_in_navidrome.csv"), only_navi, FIELDS + ["near_miss"])
        write_csv(os.path.join(outdir, "on_both.csv"), both, FIELDS)
        write_csv(os.path.join(outdir, "near_misses.csv"), near,
                  ["key", "ipod_path", "ipod_duration", "navidrome_path", "navidrome_duration", "diff"])

    # Markdown
    L = []
    L.append("# Library report %s\n" % stamp)
    L.append("## Summary\n")
    if ipod:
        L.append("- iPod: %d audio files (%s), %d with usable tags." % (
            len(ipod), human(sum(r["size"] for r in ipod)), len(good_i)))
    if navi:
        L.append("- Navidrome: %d audio files (%s), %d with usable tags." % (
            len(navi), human(sum(r["size"] for r in navi)), len(good_n)))
    if ipod:
        L.append("- Duplicates on the iPod: %d songs stored more than once; removing the suggested "
                 "extras would free %s (suggestion only, nothing was changed)." % (dup_groups, human(freed)))
    if ipod and navi:
        L.append("- On both: %d iPod files. Only on the iPod: %d (may be the only copy). "
                 "Only in Navidrome: %d (candidates to sync)." % (len(both), len(only_ipod), len(only_navi)))
        L.append("- %d same-name pairs have a duration mismatch over %gs (near misses) for you to judge." % (
            len({(n['ipod_path']) for n in near}), DUR_TOL))
    L.append("- %d files had unreadable or missing tags. Scan took %.0fs." % (len(bad), elapsed))
    L.append("\nMatching: normalised (artist, title) plus duration within %g s. This report only read tags; "
             "nothing on either device was modified.\n" % DUR_TOL)

    L.append("## Counts\n")
    for label, recs in (("iPod", ipod), ("Navidrome", navi)):
        if not recs:
            continue
        codecs, groups = side_stats(recs)
        L.append("### %s\n" % label)
        L.append("Formats: " + ", ".join("%s %d" % kv for kv in sorted(codecs.items(), key=lambda x: -x[1])) + "\n")
        L.append("| Folder group | Files | Size |\n|---|---|---|")
        for g, (c, s) in sorted(groups.items()):
            L.append("| %s | %d | %s |" % (g, c, human(s)))
        L.append("")

    if ipod:
        L.append("## Duplicates on the iPod\n")
        L.append("%d groups; could free %s. KEEP preference: lossless > bitrate > `Music/` over "
                 "`iPod_Control/` > larger file.\n" % (dup_groups, human(freed)))
        L.append(md_table(dup_rows, [("Grp", lambda r: r["dup_group"]), ("Suggest", lambda r: r["suggestion"]),
                                     ("Artist", lambda r: r["artist"]), ("Title", lambda r: r["title"]),
                                     ("Fmt", lambda r: r["codec"]), ("kbps", lambda r: r["bitrate"]),
                                     ("Size", lambda r: human(r["size"])), ("Path", lambda r: r["relpath"])]))
    if ipod and navi:
        cols = [("Artist", lambda r: r["artist"]), ("Title", lambda r: r["title"]), ("Album", lambda r: r["album"]),
                ("Fmt", lambda r: r["codec"]), ("Path", lambda r: r["relpath"]),
                ("Near miss", lambda r: r.get("near_miss", ""))]
        L.append("## Only on the iPod (%d) - may be the only copy\n" % len(only_ipod))
        L.append(md_table(only_ipod, cols))
        L.append("## Only in Navidrome (%d) - sync candidates\n" % len(only_navi))
        L.append(md_table(only_navi, cols))
        L.append("## On both\n\n%d iPod files have a match in Navidrome (see on_both.csv).\n" % len(both))
        L.append("## Near misses (same artist+title, duration differs > %g s)\n" % DUR_TOL)
        L.append(md_table(near, [("Key", lambda r: r["key"]), ("iPod s", lambda r: r["ipod_duration"]),
                                 ("Navidrome s", lambda r: r["navidrome_duration"]), ("Diff", lambda r: r["diff"]),
                                 ("iPod path", lambda r: r["ipod_path"])]))
    L.append("## Unreadable / untagged (%d)\n" % len(bad))
    L.append(md_table(bad, [("Side", lambda r: r["side"]), ("Reason", lambda r: r["error"]),
                            ("Path", lambda r: r["path"])]))
    with open(os.path.join(outdir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("Report written to %s" % outdir)
    return dict(outdir=outdir, ipod=ipod, navi=navi, only_ipod=only_ipod, only_navi=only_navi,
                both=both, dup_rows=dup_rows, bad=bad)


def main():
    ap = argparse.ArgumentParser(description="Read-only iPod vs Navidrome library comparison")
    ap.add_argument("--ipod")
    ap.add_argument("--navidrome")
    ap.add_argument("--out", default=None, help="parent folder for reports (default: <project>/reports)")
    a = ap.parse_args()
    if not a.ipod and not a.navidrome:
        ap.error("give --ipod and/or --navidrome")
    for label, p in (("--ipod", a.ipod), ("--navidrome", a.navidrome)):
        if p and not os.path.isdir(p):
            sys.exit("ERROR: %s path %r is not a mounted directory. Nothing was done." % (label, p))
    run_report(a.ipod, a.navidrome, a.out)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Generate a fake music library for the simulator.

Every song is a short FLAC tone (made with macOS's built-in `afconvert`) with
real tags: artist, album artist, album, title, track and disc number, year.
The names are invented, and chosen to exercise the interface:
  - about 40 artists and 70 albums, so lists scroll
  - names starting with "The" (sorted as if "The" were not there)
  - accented names (shown as "?" until the stage 7 font)
  - very long titles (scroll when selected, end in "…" otherwise)
  - a compilation with album artist "Various Artists"
  - two different albums both called "Greatest Hits"
  - a two-disc album, and the same song title on two albums
  - a few longer tracks (45 s) for testing Now Playing

Usage:  python3 tools/make_test_music.py rockbox/build-sim/simdisk/Music
        python3 tools/make_test_music.py simdisk-big/Music 800   (about 13,000 short songs, for speed tests)
It deletes and recreates only the folder it is given.
"""
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

RATE = 22050


def tone(path, seconds, freq):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        frames = bytearray()
        for i in range(int(RATE * seconds)):
            # gentle fade in/out so tracks don't click
            env = min(1.0, i / 2000, (RATE * seconds - i) / 2000)
            frames += struct.pack("<h", int(6000 * env * math.sin(2 * math.pi * freq * i / RATE)))
        w.writeframes(bytes(frames))


def vorbis_comment(tags):
    vendor = b"ipod-ui test music"
    out = struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", len(tags))
    for k, v in tags:
        c = f"{k}={v}".encode("utf-8")
        out += struct.pack("<I", len(c)) + c
    return out


def tag_flac(src, dst, tags):
    """Copy a FLAC file, replacing its comment block with our tags."""
    data = open(src, "rb").read()
    assert data[:4] == b"fLaC"
    pos, blocks = 4, []
    while True:
        hdr = data[pos]
        last, btype = hdr & 0x80, hdr & 0x7F
        size = int.from_bytes(data[pos + 1:pos + 4], "big")
        body = data[pos + 4:pos + 4 + size]
        pos += 4 + size
        if btype != 4:                      # drop any existing VORBIS_COMMENT
            blocks.append((btype, body))
        if last:
            break
    blocks.append((4, vorbis_comment(tags)))
    out = bytearray(b"fLaC")
    for i, (btype, body) in enumerate(blocks):
        flag = 0x80 if i == len(blocks) - 1 else 0
        out += bytes([flag | btype]) + len(body).to_bytes(3, "big") + body
    out += data[pos:]
    open(dst, "wb").write(out)


def safe(name):
    return "".join(c if c.isalnum() or c in " -_.,()'&" else "_" for c in name).strip()


# ---- the library ----------------------------------------------------------

SPECIAL = [
    # (artist, album artist or None, album, year, [titles] or count, disc)
    ("The Paper Lanterns", None, "Night Ferry", 2011,
     ["Intro", "Harbour Lights", "Night Ferry", "A Very Long Song Title That Keeps Going Well Past The Edge Of The Screen", "Undertow", "Last Boat Home"], None),
    ("The Paper Lanterns", None, "Greatest Hits", 2019,
     ["Harbour Lights", "Paper Moon", "Lanterns", "Night Ferry (Live)"], None),
    ("Halcyon Drive", None, "Greatest Hits", 2015,
     ["Overdrive", "Blue Hour", "Halcyon", "Parallel Lines", "Slow Burn"], None),
    ("Björn Ågård", None, "Sånger från Norr", 2008,
     ["Älven", "Midnattssol", "Fjäll", "Ödemark"], None),
    ("Les Étoiles Filantes", None, "Café de Minuit", 2016,
     ["Café de Minuit", "Rêverie", "Élan", "Déjà Vu", "Fin"], None),
    ("Zoë Novák", None, "Přístav", 2021,
     ["Řeka", "Světlo", "Intro"], None),
    ("Marina Okafor", "Various Artists", "Summer Sessions", 2020, ["Sunlit"], None),
    ("Halcyon Drive", "Various Artists", "Summer Sessions", 2020, ["Coastline"], None),
    ("Kestrel", "Various Artists", "Summer Sessions", 2020, ["Heatwave"], None),
    ("Orla Finch", "Various Artists", "Summer Sessions", 2020, ["Paper Planes"], None),
    ("Cobalt Avenue", None, "Twin Rivers", 2018, ["North Fork", "Confluence", "Delta"], 1),
    ("Cobalt Avenue", None, "Twin Rivers", 2018, ["South Fork", "Oxbow", "Estuary", "Sea"], 2),
    ("An Artist Whose Name Is Much Too Long For One Line", None,
     "An Album Title That Is Also Far Too Long To Fit", 2012, ["Short", "Medium Length Title"], None),
]

FIRST = ["Amber", "Silver", "Northern", "Quiet", "Electric", "Paper", "Hollow", "Velvet", "Static", "Golden",
         "Lunar", "Copper", "Wild", "Glass", "Crimson", "Distant", "Echo", "Neon", "Rust", "Willow"]
SECOND = ["Harbour", "Pines", "Signals", "Atlas", "Arcade", "Foxes", "Tides", "Lights", "Season", "Rivers",
          "Saints", "Machines", "Gardens", "Parade", "Summit", "Avenue", "Hearts", "Satellites", "Owls", "Circus"]
WORDS = ["Morning", "Lights", "River", "Gold", "Weather", "Home", "Static", "Fire", "Glass", "Shadow",
         "Silver", "Ocean", "Window", "Paper", "Echo", "Signal", "Hollow", "Bloom", "Wire", "Ember",
         "Northern", "Quiet", "Run", "Fall", "Rise", "Waves", "Island", "Highway", "Lantern", "Satellite"]


def bulk(rng, artists=30):
    out = []
    used = set()
    for i in range(artists):
        while True:
            name = f"{rng.choice(FIRST)} {rng.choice(SECOND)}"
            if artists > 30:                     # big libraries: keep names unique
                name += f" {i}"
            if i % 6 == 0:
                name = "The " + name
            if name not in used:
                used.add(name)
                break
        for a in range(rng.randint(1, 3)):
            album = " ".join(rng.sample(WORDS, rng.randint(1, 3)))
            n = rng.randint(4, 12)
            titles = [" ".join(rng.sample(WORDS, rng.randint(1, 4))) for _ in range(n)]
            out.append((name, None, album, rng.randint(1975, 2024), titles, None))
    return out


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    root = sys.argv[1]
    artists = int(sys.argv[2]) if len(sys.argv) == 3 else 30   # e.g. 800 for a speed test
    short = 3 if artists <= 30 else 1
    if not root.rstrip("/").endswith("Music"):
        sys.exit("Refusing: the target folder should be .../simdisk/Music")
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root)

    rng = random.Random(4)                       # same library every run
    tmp = tempfile.mkdtemp()
    bases = {}

    def base(seconds):
        if seconds not in bases:
            wav = os.path.join(tmp, f"{seconds}.wav")
            flac = os.path.join(tmp, f"{seconds}.flac")
            tone(wav, seconds, 330 + 20 * len(bases))
            subprocess.run(["afconvert", "-f", "flac", "-d", "flac", wav, flac], check=True)
            bases[seconds] = flac
        return bases[seconds]

    songs = 0
    for idx, (artist, albumartist, album, year, titles, disc) in enumerate(SPECIAL + bulk(rng, artists)):
        folder = os.path.join(root, safe(albumartist or artist), safe(album))
        os.makedirs(folder, exist_ok=True)
        for n, title in enumerate(titles, 1):
            seconds = 45 if idx < 3 else short           # first albums get longer tracks
            tags = [("ARTIST", artist), ("ALBUM", album), ("TITLE", title),
                    ("TRACKNUMBER", str(n)), ("DATE", str(year))]
            if albumartist:
                tags.append(("ALBUMARTIST", albumartist))
            if disc:
                tags.append(("DISCNUMBER", str(disc)))
            prefix = f"{disc}-" if disc else ""
            name = f"{prefix}{n:02d} {safe(title)[:60]}.flac"
            tag_flac(base(seconds), os.path.join(folder, name), tags)
            songs += 1

    shutil.rmtree(tmp)

    # Two playlists next to Music/: one with absolute paths (one written the
    # Windows way), one with paths relative to the playlist, plus a song that
    # does not exist, which should still be listed by its file name.
    pl_dir = os.path.join(os.path.dirname(root.rstrip("/")), "Playlists")
    shutil.rmtree(pl_dir, ignore_errors=True)
    os.makedirs(pl_dir)
    files = sorted(os.path.relpath(os.path.join(d, f), os.path.dirname(root.rstrip("/")))
                   for d, _, fs in os.walk(root) for f in fs if f.endswith(".flac"))
    rng.shuffle(files)
    with open(os.path.join(pl_dir, "Road Trip.m3u"), "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        for i, p in enumerate(files[:25]):
            f.write(("\\" + p.replace("/", "\\") if i == 3 else "/" + p) + "\n")
    with open(os.path.join(pl_dir, "Favourites.m3u8"), "w", encoding="utf-8") as f:
        f.write("\ufeff#EXTM3U\r\n")
        for p in files[25:37]:
            f.write("../" + p + "\r\n")
        f.write("../Music/Missing Artist/Missing Song.flac\r\n")
    print(f"Wrote {songs} songs to {root}, and 2 playlists to {pl_dir}")


if __name__ == "__main__":
    main()

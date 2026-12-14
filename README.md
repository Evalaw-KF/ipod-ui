# iPod 4G custom interface (Rockbox fork)

> **Code:** the Rockbox fork with the new interface is at [Evalaw-KF/ipod-ui-rockbox](https://github.com/Evalaw-KF/ipod-ui-rockbox) (branch `ipod-ui`, code in `apps/newui/`). This repo holds the docs, roadmap and Mac-side tools. To build, clone the fork into `rockbox/` here.

The goal is a simple, clean, iPod-like interface for an **iPod 4th generation (greyscale Click Wheel, 2004)** with an iFlash-ATA1 board. It keeps Rockbox's engine (drivers, playback, codecs including FLAC, gapless playback, the music database and battery handling) and **replaces Rockbox's menus and settings screens entirely** with our own UI.

## Hardware

- PortalPlayer PP5020, a dual-core ARM7TDMI running at about 80 MHz, with 32 MB of RAM
- A 160×128 LCD with 4 shades of grey (2 bits per pixel)
- A click wheel plus five buttons: Menu, Play/Pause, Back, Forward and Select
- No networking. The Bluetooth transmitter is passive and can't be controlled from software.
- Rockbox calls this device the `ipod4g` target.

## Plan and status

| Step | What | Status |
|---|---|---|
| 1 | Mock up the main screens at the real 160×128 size, in 4 greys | **Done. Approved 2026-12-13** |
| 2 | Set up the Rockbox build environment on the Mac: the ARM cross-compiler and the SDL simulator for `ipod4g` | **Done 2026-12-13** |
| 3 | Build the new interface screen by screen and test each one in the simulator | **In progress: stage 1 of 7 done** |
| 4 | Install on the iPod safely, with a written recovery plan | Not started |

### Step 1: design (approved)

- Open [design/mockups.html](design/mockups.html) in a browser. It contains:
  - the design direction and its principles
  - a **clickable prototype** with a click wheel, controlled by the keyboard, a trackpad or dragging around the wheel
  - still frames of every main screen
  - three side-by-side choices that need your decision
  - the specification: palette, grid, type metrics and motion
- Everything is drawn pixel by pixel at 160×128 in 4 shades. There are no browser fonts or anti-aliasing on the "screen".
- The page uses a custom bitmap font (8 px caps, 6 px x-height). Its glyph data is in the HTML and will be converted to Rockbox's font format in step 3.

**Decisions made (2026-12-13):**

1. Selection style: **inverted black bar**
2. Now Playing alignment: **left-aligned**
3. "Now playing" strip on the main menu: **off** (exactly the four items)

4. Main menu title: **keep "iPod"**
5. Library: **Latin-script titles only**. The library is the user's Navidrome collection, copied to the iPod as files. The font needs full Latin coverage (Latin-1 plus Latin Extended-A, for example é, ö, ñ, ø, ł, č), but no CJK or Cyrillic fallback.

## Design decisions so far

- **Contrast first.** Primary text is black on white. Dark grey is only for secondary information. Light grey is only for lines and tracks, never for text, because the 4G LCD has low contrast.
- **One typeface, two weights.** Bold is used only for screen titles and the Now Playing song title.
- **Grid.** The header is 18 px plus a 1 px hairline. List rows are 18 px, with six visible. Margins are 8 px on the left and right.
- **Focus.** A full-width inverted bar marks the selected row and glides between rows. Only the selected row scrolls long text. Other rows end in "…".
- **No album art and no list icons.** This keeps screens calm and readable.
- **Settings change in place.** Pressing Select cycles the value, so there are no sub-screens. The settings are Shuffle, Repeat, Backlight, Equalizer and About.
- **Now Playing.** The wheel changes the volume. Select switches to scrubbing through the song, and pressing it again switches back.
- **Backlight.** When the screen is dark, the first press only wakes it.
- **Sorting.** "The" is ignored when sorting artists.
- **Motion.** Screens slide in 160 ms and lists scroll smoothly. All motion can be turned off with no change to the layout, which is the fallback if the real LCD can't redraw fast enough.

## Known risks and open questions

- Contrast setting? The 4G LCD supports software contrast (`HAVE_LCD_CONTRAST`), and Apple's original firmware had a Contrast setting. It could be added to Settings if the real screen looks washed out.

- The real LCD's greys and contrast differ from the browser simulation. This gets checked on the device in step 4, or sooner with a photo of the real screen.
- Smooth motion depends on how fast the 4G LCD can redraw. This will be measured in step 3.
- The font is ASCII only for now. It needs Latin-1 and Latin Extended-A before installing (decided: Latin-script titles only).
- The simulator may not be an exact match for real hardware timing.

## Step 2: build environment (done)

**Your Mac (checked 2026-12-13, read-only):** Apple Silicon (arm64), macOS 27.0.1, Xcode with Apple clang 21, Homebrew 7.0 at /opt/homebrew, 276 GB free. Already present: git, curl, xz, bzip2, gzip, patch, flex, bison, and Apple's make 3.81 and libtool. Missing: GNU make, GNU readlink and GNU sed, texinfo, autoconf, automake and SDL2.

**What the Rockbox source says it needs** (from `tools/rockboxdev.sh` and `tools/configure` on the master branch):

- The ARM cross-compiler is built by Rockbox's own script, `tools/rockboxdev.sh`, with target `a`. It builds gcc 9.5.0 and binutils 2.38 and applies Apple Silicon patches automatically. On a Mac it requires the Homebrew tools `gmake`, `greadlink` and `gsed`, plus `makeinfo`, `autoconf`, `automake`, `libtool`, `flex` and `bison`. It downloads its own gmp, mpfr, mpc and isl, so we don't install those.
- The install location is set by the `RBDEV_PREFIX` variable. The default is `/usr/local`, which is system-wide. **We'll point it at `toolchain/` inside this project instead.**
- The simulator uses SDL2, which it finds through `sdl2-config`. `ipod4g` is model 24 ("4G Grayscale") in `tools/configure`, and the simulator is build type `S`.
- **Confirmed after cloning:** on macOS, `tools/configure` (around line 415) swaps Apple clang for Homebrew's `gcc-16` when it builds the simulator. It also uses SDL threads, because macOS 26.4 and later blocks Rockbox's usual thread trick. So the simulator needs `brew install gcc`, which provides GCC 16.2.

**Progress (2026-12-13):**

| # | What | Status |
|---|---|---|
| A | Clone `https://github.com/Rockbox/rockbox.git` into `rockbox/` and create the branch `ipod-ui` | **Done.** 628 MB. Upstream tip: `c144658df1` (2026-10-14) |
| B | `brew install make coreutils gnu-sed texinfo autoconf automake libtool sdl2` | **Done.** Homebrew also pulled in gmp, m4 and sdl3 as dependencies. `sdl2` is now provided by **sdl2-compat 2.32.76**, which is SDL2 on top of SDL3. `sdl2-config` works. |
| B2 | `brew install gcc` (GCC 16.2, which the macOS simulator build requires, see above) | **Done.** `gcc-16` is GCC 16.2.0. Homebrew also pulled in isl, mpfr and libmpc as dependencies. |
| C | Build the ARM toolchain: `RBDEV_PREFIX=~/Projects/ipod-ui/toolchain tools/rockboxdev.sh --target=a`, with output in `toolchain-build.log` | **Done.** `toolchain/bin/arm-elf-eabi-gcc` is GCC 9.5.0 |
| D | Configure and build the ipod4g simulator (model 24, type `S`) in `rockbox/build-sim/`, then run it | **Done.** Built with gcc-16, SDL threads and shared SDL2, with output in `sim-build.log`. It runs (stock Rockbox UI). |
| E | Build a normal ipod4g firmware once, without installing it, to prove the cross-compiler works | **Done.** Stock `rockbox/build-ipod4g/rockbox.ipod` built cleanly (1.1 MB), with output in `fw-build.log`. Not installed anywhere. |

**Project location (2026-12-13): `~/Projects/ipod-ui`.** Rockbox's build refuses paths that contain spaces, so the project must stay in a space-free folder. It was moved here from a temporary folder.

Tools verified on the PATH: gmake 4.4.1, greadlink, gsed, makeinfo (texinfo 7.3), autoconf, automake, glibtool, flex, bison and sdl2-config.

Watch: sdl2-compat's `sdl2-config` doesn't support `--static-libs`. Rockbox's configure falls back to `--libs` (line 467), which should be fine, but this is the first thing to look at if the simulator fails to link.

**Undoing step 2:** delete `rockbox/` and `toolchain/`, then run `brew uninstall make coreutils gnu-sed texinfo autoconf automake libtool sdl2` (add `gcc` if it was installed). Homebrew's `brew autoremove` then removes the leftover dependencies: gmp, m4 and sdl3. Nothing else on the Mac changes. The iPod isn't involved in step 2.

## Step 3: building the new interface

**Progress:**

- **Stage 1, the skeleton: done (2026-12-13) and checked by the user in the simulator.**
  - `apps/main.c` now calls `newui_main()` instead of `root_menu()`. That is a one-line change, plus one `#include`.
  - `apps/SOURCES` gained `newui/newui.c`, `newui/gfx.c` and `newui/font_ui.c`.
  - `apps/newui/gfx.c` holds the drawing layer: the 4 shades, clipping, rounded rectangles, icons, battery and text with "…" truncation.
  - `apps/newui/font_ui.c` is **generated** from `design/mockups.html` by `tools/newui_gen_font.py`. To regenerate it, run this from inside `rockbox/`:
    `python3 tools/newui_gen_font.py ../design/mockups.html apps/newui/font_ui.c`
  - `apps/newui/newui.c` shows the header (play state or Hold lock, the title "iPod", battery) and the main menu with the inverted bar. The wheel moves the bar. Select shows a placeholder. Tapping Play toggles play/pause, and holding Play for 2 s powers off. When the backlight is off, the first press only wakes it.
- **Stage 2, the list, screens and Settings: done and committed (`93e4885c0b`, 2026-12-13).**
  - `apps/newui/list.c` is the list widget. The bar glides between rows (a quarter of the way per 10 ms), scrolling is smooth, a scrollbar appears when there are more than 6 rows, and the selected title scrolls if it's too long (after 1.2 s, at 28 px/s). Rows that aren't selected end in "…".
  - `apps/newui/newui.c` holds the screen stack (up to 8 deep), the 160 ms ease-out slides (push from the right, Menu slides back), a header that changes at once instead of sliding, and the message box with its lock icon for Hold. It redraws at about 50 fps while animating and otherwise sleeps.
  - `apps/newui/menus.c` has the Main, Music (placeholders until stage 3), Settings and About screens. Settings change in place and are saved with `settings_save()`. Shuffle reshuffles or unshuffles the current playlist the same way Rockbox's own setting does. Repeat cycles Off, One, All. Backlight cycles 5, 10, 20 and 30 s, then Always on. The EQ uses `eq_enabled_option_callback`. About shows the real disk capacity and free space.
  - Also checked as a real iPod build in `build-ipod4g/`: it compiles cleanly with no warnings. Nothing was installed.
  - Tested by driving the simulator with keys:
    - Menus open and Back returns with the selection kept. Placeholder messages show and Menu dismisses them.
    - Shuffle, Repeat, Backlight (all 5 values) and Equalizer cycle correctly.
    - About shows the disk and ignores the wheel.
    - Settings survive a power-off and restart.
    - A frame log showed the slide easing out over about 140 ms, both forwards and back.
  - Two small changes to the simulator only (they don't affect the iPod build):
    - `button-sdl.c` keeps a very quick key tap for 3 ticks, because Rockbox only accepts a button it sees twice in a row and automated taps were being lost.
    - `system-sdl.c` reads `ROCKBOX_SIM_ROOT` so the app bundle can find `simdisk/`.
  - Settings are written when the disk goes idle or at power-off (Rockbox's own behaviour), into `config.cfg.new`, which is moved into place on the next boot.

- **Stage 3, the library: done and committed (`d5848aabb0`, 2026-12-13).**
  - `apps/newui/library.c` handles Artists > (All Songs | albums) > songs, Albums > songs, Songs, and Playlists (`.m3u`/`.m3u8` in `/Playlists` and Rockbox's playlist folder). Rows are loaded from the database when a screen opens and freed when it closes. Sorting ignores case, accents and a leading "The".
  - When there's no database, the interface starts building one, and Music says "Updating library" until it's ready.
  - Engine changes:
    - `tagcache.c`: the "canonical artist" now prefers the album artist, so compilations sit under "Various Artists" (iPod behaviour).
    - Simulator only: the database commit can use free memory, because the simulator has no directory cache. The real iPod already commits at runtime through its directory cache.
  - Test data: `tools/make_test_music.py` writes 459 tagged FLAC tones plus 2 playlists into the simulator's drive, using macOS's built-in `afconvert`.
  - Verified in the simulator:
    - Artist order, and the artist screen.
    - Track and disc order.
    - The compilation listed under Various Artists.
    - Long titles scrolling, and the header centring.
    - Albums, Songs, and both playlists: relative paths, Windows paths and a missing file.
  - Not yet verified: the About counts (expected 459 songs, 38 artists, 59 albums), and repeated open/close of big lists.
  - Known limitations:
    - Two albums with the same name by different artists (two "Greatest Hits") are merged in the top-level Albums list. They're correct under each artist. To revisit in stage 6.
    - Selecting a song shows "Playing comes in stage 4".
  - Simulator app: `NEWUI_DEBUG_LOG` writes key events to `sim-keys.log`, and App Nap is disabled because it was dropping keystrokes to the background window.

- **Stage 4, playback and Now Playing: done and committed (`380d3dae15`, 2026-12-13).**
  - Selecting a song in any song list (album, artist, Songs, playlist) replaces the play queue with that list and starts at the chosen song. If Shuffle is on, the rest is shuffled. Missing playlist files are skipped.
  - Shuffle Songs plays the whole library shuffled.
  - Now Playing (`apps/newui/nowplaying.c`):
    - Shows "N of M", the shuffle/repeat icons, title, artist and album (long lines scroll), and the progress bar with elapsed and remaining time.
    - The wheel changes volume, with a volume bar for 1.5 s.
    - Select enters scrub mode: the wheel moves 3 s per click, and the seek happens once the wheel rests.
    - With nothing playing, it says how to start.
  - On every screen, Left restarts the song (or goes to the previous one in its first 3 s), Right skips, and Play pauses.
  - Verified in the simulator: the empty screen, Shuffle Songs, next song, the volume bar, playing from an album at the chosen song, scrubbing, and Left restarting the song.
  - Not yet: holding Left/Right to rewind/fast-forward (stage 6), and a speed check on a big library. Starting a list looks up each song's file in the database, which may take a moment with thousands of songs on the real disk.
  - Simulator tip: `MUTE=1 sh tools/make-simapp.sh` builds a silent simulator, so test tones don't play through the Mac's speakers.

- **Stage 5, system states: done and committed (`f86026a2b6`, 2026-12-13).** The low-battery warning was later seen working in the simulator.
  - **Connected to a computer:** a plain "Connected / Eject the iPod on your computer before you unplug it." screen replaces Rockbox's USB logo. Rockbox's own USB handling is unchanged (one small drawing hook in `apps/gui/usb_screen.c`), including its check for a new `rockbox.ipod` after you copy one over.
  - **After unplugging:** the interface returns to the main menu, and the library is rescanned for added, changed and deleted files.
  - **Updating Library:** while the database is built or rescanned, Music shows "Updating Library", the folders checked so far and, when Rockbox knows it, a progress bar. It turns into the Music menu when done. Lists opened before a rescan won't open stale entries; they ask you to go back.
  - **Low battery:** a "Battery low" message once below 10% when not charging. Rockbox still powers off safely by itself when the battery is empty.
  - **Hold:** done in stage 2 ("Hold is on" with the lock icon).
  - Verified in the simulator: the Connected screen, returning to the main menu after unplugging, and the library working afterwards.
  - Not verified: the Updating Library screen, because the simulator builds the 459-song database too fast to see it (it'll show on the real iPod's first boot), and the low-battery warning (the simulator's battery doesn't drain). Both are for the on-device check.

- **Stage 6, motion and performance: done and committed (`788c6a382d`, 2026-12-13).**
  - Wheel acceleration in lists uses Rockbox's own curve, so a fast spin moves further.
  - Holding Left/Right rewinds or fast-forwards: 4x speed, then 16x after 3 s, with the scrub marker shown. Not tested, because the screen-control tool can't hold a key.
  - The Albums list keeps same-named albums by different artists apart, shown as "Greatest Hits (Artist)". Verified: 1,644 rows on the big test library, exactly the number of album-and-artist pairs. Opening one shows only that artist's songs.
  - Big lists (over 200 songs) start in 20 songs and top up 20 at a time while playing. The iPod's processor needs about 10 s per 2,000 songs to build a queue. Verified: songs keep playing past the first 20, and Now Playing shows e.g. "4 of 13189".
  - Big test library: `python3 tools/make_test_music.py simdisk-big/Music 800` makes 13,189 one-second songs in a separate simulated disk. Run it with `MUTE=1 SIMDISK=$PWD/simdisk-big sh tools/make-simapp.sh`.
  - Simulator timings on 13,189 songs: Songs 60 ms, Albums 100 ms, starting playback under 10 ms. Expect these to be many times slower on the iPod; check on the device.

- **Stage 7, accented letters: done and committed (`70fc01d0b3`, 2026-12-13).**
  - The font now covers all of Latin-1 (U+00A0–U+00FF) and Latin Extended-A (U+0100–U+017F): 224 characters. It also fills the ASCII gaps: $ @ \ ^ ` { | } ~.
  - Glyphs are 12 rows tall, with 2 rows above the cap line for accents on capitals. Existing text sits on exactly the same pixels as before.
  - Accented letters are composed by `rockbox/tools/newui_gen_font.py` from base letter plus accent. Letters without a base (Æ Ø ß Ł Œ…) are hand-drawn. Regenerate with `python3 rockbox/tools/newui_gen_font.py`; add `--preview FILE` for a text picture of every glyph.
  - Verified in the simulator: "Björn Ågård" and "Les Étoiles Filantes" render correctly. Any other script (Cyrillic, Japanese…) still shows "?".
  - Built by a Sonnet subagent and reviewed by Opus.

- **Step 4, install: installed on EVAN'S IPOD (2026-12-13).** It already had Rockbox 4.0 and its bootloader, so only `.rockbox` was replaced: old database deleted, `rockbox.zip` unpacked (firmware `70fc01d0b3M`, plus the playlist `/<HDD0>/` fix, since committed). Backup of the previous `.rockbox` and playlists: `~/ipod-backup/rockbox-4.0/`. Confirmed working on the device by the user (2026-12-13). See [INSTALL.md](INSTALL.md). Built: `rockbox/build-ipod4g/rockbox.zip` (the files for the iPod), `tools/bootloader-ipod4g.ipod` (bootloader built from source) and `tools/ipodpatcher` (the installer, built from source). Nothing has touched the iPod. Researched and drafted by a Sonnet subagent, reviewed by Opus. Still unconfirmed: anything iFlash-specific, and whether macOS asks for Full Disk Access.

- **Battery display and log (2026-12-13, on the iPod):** while charging the icon animates instead of showing a percentage; capacity set to 1050 mAh; `.rockbox/battery-log.csv` logs voltage, % and state every minute for calibration.
- **Battery readout (2026-12-13):** a charging bolt in the header, and Battery (% and voltage) and Charger rows in Settings › About. On the iPod. Added to check reports that the battery icon doesn't rise after charging. The 4G's voltage-to-percent table is uncalibrated upstream (borrowed from the iPod Photo), so the voltage is what to trust: about 4.1 V or more at rest means full. `iPod_Control` holds 604 iTunes-synced songs that are in the library; kept. The iPod has an aftermarket 3.7 V 1050 mAh battery (stock is about 630 mAh), so a full charge takes several hours. While charging, the percentage runs far ahead of the real charge (about 1% every 18 s seen); trust Charger = "Charged".

- **Resume after switching off (2026-12-13, on the iPod):** the last song comes back paused at the same position after a restart. Tested in the simulator (resumed "Undertow" at 0:14, paused). Limits: a very large list resumes only the songs already queued; Rockbox shows a brief "Wait" while it reloads the queue.

- **Settings additions (2026-12-13, on the iPod):** Sound Check, Sleep Timer, Clicker, Contrast. Sound Check and Sleep Timer checked in the simulator; Clicker and Contrast can only be checked on the iPod. If a contrast setting ever makes the screen hard to read, turn Hold on while the iPod starts: Rockbox resets all settings to defaults.

- **Library report and copy to the server (2026-12-13):** `tools/library_report.py` (read-only) found on the iPod 807 songs: 203 FLAC in `Music/` (essentially the Navidrome library) and 604 iTunes MP3s in `iPod_Control/`, of which 117 are duplicates of other iPod files and 488 existed nowhere else. Those 488 (4.16 GB) were copied add-only to the Navidrome share `smb://MEDIAPI.local/music` with `tools/copy_to_server.py` (verified by SHA-256, 0 failed); the server now has 694 songs. Reports in `reports/`. macOS wrote a 4 KB `._` metadata file beside each copy; those 521 files were deleted afterwards with your OK (list in `reports/copy-to-server-20261213-141711/appledouble_from_copy.txt`). Nothing was deleted from the iPod. The Python venv for these tools is `tools/.venv` (mutagen only).

- **Duplicates removed from the iPod (2026-12-13):** 117 duplicate iTunes MP3s deleted from `iPod_Control` with your OK (1.06 GB); each had a kept copy (the FLAC in `Music/`, or the other MP3) checked before deleting. Log: `reports/library-report-20261213-140946/removed_duplicates.log`. Kept on purpose: George Michael – Careless Whisper and its "(2)" copy, both used by the Eighties Pop playlist. The iPod now has 690 songs.

- **Navidrome-only songs added to the iPod (2026-12-13):** 5 FLACs copied add-only into `Music/Songs` ("Artist - Title.flac"), verified by SHA-256: Bone Thugs‐n‐Harmony, Carly Rae Jepsen, Florence + The Machine ("(Lungs version)", a different version from the one already there), Lange, Porch Light. The iPod now has 695 songs. macOS left five 4 KB `._` files beside them; Rockbox's library scan skips names starting with ".", so they're harmless and were left.

- **Sync tool (2026-12-13):** `tools/ipod_sync.py` compares the iPod with Navidrome and copies what's missing both ways, add-only and verified; dry run by default, `--apply --eject` to do it. How to use it: INSTALL.md, "Keeping the iPod and Navidrome in step". First real dry run: nothing to copy either way (iPod 695 songs, server 694).

- **Faster Songs and About (2026-12-13, on the iPod):** Rockbox's "database in RAM" option is now on by default (it was off, so every list read the database from the card), and About counts once per library state. List-load times on the iPod are logged to `.rockbox/newui-timing.log`.

- **Play Next and smart lists (2026-12-13, on the iPod):** hold Select on a song, album or artist to play it next. Playlists now starts with Recently Added, Most Played and Recently Played (100 each). Play counts are recorded from now on (Rockbox's runtimedb, now on by default); a song counts when it finishes or is skipped after 15 s. Measured on the iPod after the speed fix: Songs list (695) loads in 70 ms, About counts in under 10 ms.

- **Lock screen and Date & Time (2026-12-13, on the iPod):** with Hold on for 5 s any screen switches to a lock screen (big clock in 35-Adobe-Helvetica-Bold, already on the iPod; day and date; what's playing with a progress bar). Hold off returns to the screen underneath. Settings › Date & Time sets the clock and 24/12-hour. Confirmed working on the iPod, including Date & Time.
- **Battery log read (2026-12-13 21:07, 434 lines, copy in `~/ipod-backup/battery-logs/`):** a full charge went 3.87 V → 4.195 V in about 3 h 10 min, then "Charged" at **4.19–4.20 V**, so the 1050 mAh cell does fill completely. Discharge seen so far only 3.95 → 3.80 V (about 12 % per hour of use by the current table). Still needed for calibration: a discharge to empty.

- **Letter jump, Genres, EQ presets (2026-12-13, on the iPod):** built by three Sonnet agents in parallel, reviewed and tested together. Confirmed working on the iPod. Fast scrolling through a long list shows a big first letter; Music › Genres › Artists › Albums › Songs; Settings › EQ has 14 presets, previewed while scrolling. Simulator testing now uses a scripted-input mode (`SCRIPT=steps.txt sh tools/make-simapp.sh`, see `script_button()` in newui.c).

- **Clock, alarm, album art, lyrics, Extras (2026-12-13, on the iPod):** three Sonnet agents in parallel, reviewed and tested together with the sim script. Settings › Clock puts the time in the header; Settings › Alarm wakes the iPod daily via the RTC alarm and ramps the volume up; Now Playing shows 56×56 album art (embedded JPEG or cover.jpg/folder.jpg) and, with a `.lrc` next to the song, hold Select for lyrics; main menu › Extras has Clock, Stopwatch, Calculator and six games. The stock 4.0 plugins are rejected by this firmware (plugin API 273 vs 287), so 9 rebuilt `.rock` files were copied to `.rockbox/rocks/apps` and `/games` (4.0 originals in `~/ipod-backup/rockbox-4.0/`). Other plugins on the iPod still won't load. Waking from off is untested.

- **Sound settings (2026-12-14, on the iPod):** Settings › Crossfeed (Rockbox's Meier crossfeed, off by default) for headphones; Sound Check's clipping protection and dithering now on by default. The iPod's settings showed EQ off and Sound Check on (Rockbox default, same as under 4.0); 691 of 695 songs carry ReplayGain tags.

- **Lyrics for the whole library (2026-12-14):** `tools/fetch_lyrics.py` looks songs up on LRCLIB (lrclib.net, free, no account) and adds `.lrc` files beside them, add-only. Of 694 songs: 619 timed, 27 plain only (not written), 21 instrumental, 27 not found. Written: 620 on the iPod, 617 on the server (two Doors songs on the server exist as both FLAC and MP3 and share one .lrc). Answers are cached in `reports/lyrics-cache.json` (private, not on GitHub). `ipod_sync.py --apply --lyrics` fetches lyrics for new songs as part of a sync.

- **Auto power-off (2026-12-14, on the iPod; power-off itself still to be confirmed):** Rockbox's idle power-off (10 min paused/stopped, on battery) never fired because the battery log wrote to the card every minute and Rockbox waits for the card to be idle too. The log now holds readings in memory while idle and writes them when the card is next used or at shutdown. New Settings › Auto Off: Off / 5 / 10 / 15 / 30 / 60 min.

**What's next:** see [ROADMAP.md](ROADMAP.md) (battery, resume after switching off, Settings additions, Navidrome sync, extras).

### Plan

**Where to cut in.** Rockbox boots in `apps/main.c`. That file loads settings, starts the music database and playback engine, and then hands control to Rockbox's menu system with a single call, `root_menu();` (around line 247). We replace that one call with our own `newui_main();`. Everything before it (drivers, codecs, database, battery, USB handling) keeps working unchanged. The old menus are left in the source but never run. We remove them later, once ours is complete, to save memory.

**Our code lives in its own folder, `rockbox/apps/newui/`:**

| File | Job |
|---|---|
| `newui.c` | Entry point, main loop, screen stack, slide transitions |
| `gfx.c` | Drawing: rectangles, rounded bars, icons, text, using Rockbox's `lcd_*` functions on the 2-bit screen |
| `font_ui.c` | Our pixel font as a C table, generated automatically from the approved mockup, so the device matches the design exactly. It has bold drawn the same way as in the mockup |
| `list.c` | The list widget: 18 px rows, the gliding bar, the scrollbar and scrolling long titles |
| `library.c` | Artists, Albums and Songs from Rockbox's database (`tagcache_search`…), and Playlists from `.m3u` files |
| `nowplaying.c` | Now Playing: track info (`audio_current_track`), volume (`setvol`), scrubbing (`audio_ff_rewind`), previous and next |
| `settings_ui.c` | Shuffle, Repeat, Backlight, EQ and About, mapped onto Rockbox's own saved settings |
| `system_ui.c` | Hold message, USB screen, "Updating Library", low battery |

All of these Rockbox functions have been confirmed to exist in the current source: `tagcache_search`, `playlist_create`, `playlist_insert_track`, `playlist_start`, `playlist_shuffle`, `audio_current_track`, `audio_pause`, `audio_resume`, `audio_next`, `audio_prev`, `audio_ff_rewind`, `get_action`, `setvol`, `backlight_set_timeout`, `button_hold`, `lcd_fillrect`, `lcd_set_foreground`, `default_event_handler` and `gui_usb_screen_run`.

**Order of work.** Each stage is built and tried in the simulator before the next one starts:

1. **Skeleton.** Swap the entry point, then draw the header and some text in our font. The goal is to prove we own the screen and the buttons.
2. **List widget, main menu and Settings.** None of these need music.
3. **Library browsing**: Artists, then Albums, then Songs, plus Playlists. This needs test music in the simulator.
4. **Playback and Now Playing**: volume, scrubbing, previous and next, play/pause, and Shuffle Songs.
5. **System states**: Hold, USB, library updating, the backlight-wake rule and low battery.
6. **Motion and polish.** Measure redraw speed and switch off any motion that isn't smooth.
7. **Font.** Add Latin-1 and Latin Extended-A (é, ö, ñ, ø, ł, č and so on).

**Hardware facts from `firmware/export/config/ipod4g.h`:** 160×128 screen, `LCD_DEPTH 2` (4 greys), the music database is available (`HAVE_TAGCACHE`), and LCD **contrast is adjustable** (`HAVE_LCD_CONTRAST`).

**Test music needed (from you):** copy a few albums into `rockbox/build-sim/simdisk/Music/`. Include some FLAC and some MP3, at least one very long title, and at least one name with accents. The simulator treats this folder as the iPod's drive.

## How to run the simulator

```bash
cd ~/Projects/ipod-ui/rockbox/build-sim
```

```bash
gmake -j8 && gmake install && ./rockboxui
```

`gmake` recompiles only what changed. `gmake install` copies the result into `simdisk/`, the simulator's pretend iPod drive. Then `./rockboxui` opens the simulator window. Put test music in `rockbox/build-sim/simdisk/`.

To use it as a normal Mac app instead (this is how Claude drives it with screen control), rebuild the wrapper after each `gmake` and open it:

```bash
sh ~/Projects/ipod-ui/tools/make-simapp.sh && open ~/Projects/ipod-ui/tools/iPodSim.app
```

Closing the window is a clean iPod power-off, so settings get saved.

## Folder layout

```
README.md              this file (what's done and what's next)
design/mockups.html    step 1: approved design mockups and clickable prototype
rockbox/               the Rockbox source, git branch `ipod-ui` (our fork)
rockbox/build-sim/     the ipod4g simulator build (simdisk/ is its pretend drive)
toolchain/             the ARM cross-compiler built by rockboxdev.sh
*.log                  build logs
```

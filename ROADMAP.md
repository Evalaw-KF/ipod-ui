# Roadmap

What could come next for the iPod 4G interface, roughly in order. Effort: **S** about an hour, **M** an afternoon, **L** a few sessions. Every item uses something the Rockbox engine or this hardware already has; nothing needs new hardware.

The hardware: 80 MHz CPU, 32 MB RAM, 160×128 screen with 4 shades of grey, click wheel with a piezo clicker, a clock that keeps time, dock connector and headphone jack, no wireless.

## 1. Battery (in progress)

| Item | Why | Effort |
|---|---|---|
| ✅ Read the battery at rest after "Charged" | Tells us whether the 1050 mAh cell fills to about 4.1–4.2 V, or is worn | waiting on you |
| ✅ Honest charging display | While charging, the percentage runs about 8 times too fast. Show the bolt and an animated fill instead, Apple-style, and the percentage only on battery | S |
| ✅ Tell Rockbox the capacity (1050 mAh) | Needed for a time-remaining estimate; currently it assumes 630 | S |
| Measure a real discharge curve | ✅ Logging built in: `.rockbox/battery-log.csv` gets a line every minute. After a few days of normal use (including one run from full to nearly empty) it gives a voltage-to-percent table for *your* battery instead of the borrowed iPod Photo one | M: one full discharge, then a table change |
| "Time remaining" in About | Uses the capacity and the measured curve | S, after the two above |

## 2. Gaps worth fixing soon

| Item | Why | Effort |
|---|---|---|
| **Fix Clock and Calculator in Extras** (reported 2026-12-13, not started) | Both open from Extras but don't work properly on the iPod. Details to collect: what happens on screen, which keys misbehave. Possibly plugin keymaps for the 4G or something newui leaves set (font, viewport) | S–M |
| ✅ **Resume after switching off** | Our interface doesn't restore what was playing or the position after a restart; Apple's does. Rockbox already saves it, but our UI doesn't read it back | M |
| On-device checks still open | Hold Left/Right to seek, wheel acceleration, how long "Updating Library" takes, list speed on your library | S, needs you holding the iPod |
| ✅ Play counts and "last played" | The database already records them; we just don't show them yet. Needed for the smart lists below | S |
| ✅ Volume normalisation ("Sound Check") | Rockbox's ReplayGain evens out loudness between songs if the files are tagged (Navidrome-tagged libraries often are). One Settings switch | S |
| ✅ Sleep timer | Stops playback after 15/30/60 min. Built into Rockbox; needs a Settings row | S |
| ✅ Clicker on/off and screen contrast | The piezo click and the greyscale screen's contrast are hardware settings Rockbox already supports | S |

## 3. Library and playback

| Item | Why | Effort |
|---|---|---|
| ✅ Letter jump when scrolling fast | A big letter overlay while spinning through Artists/Songs, like later iPods. Makes long lists usable | M |
| ✅ "Play Next" / "Add to Up Next" | Hold Select on a song or album to queue it. Uses Rockbox's playlist insert | M |
| ✅ Smart lists: Recently Added, Most Played, Recently Played | From the database's dates and counts | M |
| ✅ Genres | Another way into the library; the database already has it | S |
| Audiobooks and podcasts | Remember the position per file (Rockbox bookmarks) and optional faster playback. Speed changes cost CPU, so test battery impact | M |
| Gapless playback and crossfade | Gapless works already; crossfade is a Rockbox setting if you want it | S |
| ✅ EQ presets | Replace EQ on/off with a few presets (Bass, Vocal, Treble…) on Rockbox's equaliser | S |
| ✅ Album art on Now Playing | The 4G is listed as supporting album art. In 4 greys at about 64×64 it's recognisable but rough, and decoding costs a little battery | M, experimental |

## 4. Working with Navidrome (on the Mac)

| Item | Why | Effort |
|---|---|---|
| ✅ Sync script (`tools/ipod_sync.py`) | **Additive only: never deletes or overwrites anything on the iPod.** Step 1 is a read-only report: duplicates on the iPod, songs only on the iPod, and songs only in Navidrome. Step 2 copies only the missing songs from Navidrome on the home server, then converts playlists, cleans macOS junk files and ejects. Removing duplicates is a separate step you approve from the report | M |
| Play counts back to Navidrome | Rockbox can keep a Last.fm-style listening log (`lastfm_scrobbler` plugin). A script on the Mac can submit it to ListenBrainz or Last.fm, which Navidrome can use | M |
| ✅ Clean up duplicates | The report found 117 duplicate files on the iPod (MP3 copies of FLACs and second MP3s), about 1.0 GB. iPod-only songs are now safe on the server, so removing them is low-risk, but it still needs your yes on the list | S |

## 5. Extras (optional)

| Item | Why | Effort |
|---|---|---|
| ✅ **Lock screen** (your idea) | With the Hold switch on, after 5 s on a menu, switch to a full screen with a large time and date, plus what's playing (title, artist, progress) and the battery. Like a phone lock screen. Switching Hold off returns to where you were. The greyscale screen stays readable in daylight with the backlight off, so it works as a glanceable clock. Needs the clock to be right, so it comes with a "Date & Time" setting | M |
| ✅ Clock in the header, clock screen, alarm | The 4G keeps time; Rockbox has clock and alarm plugins | S–M |
| ✅ Extras menu for Rockbox plugins | Expose a short list of plugins (clock, stopwatch, a game or two) | S |
| ✅ Lyrics (and 620 .lrc files fetched from LRCLIB) | Rockbox's `lrcplayer` shows timed `.lrc` lyrics alongside the song | M |
| Large-text option | A bigger font for the lists | M |

## Not possible on this hardware

- Colour, video, or a Cover Flow-style album wall: the screen is 4-shade greyscale, and the CPU and RAM are too small for smooth animation of many covers.
- Wi-Fi, Bluetooth, or streaming straight from Navidrome: no radio hardware. Music has to be copied over USB.
- Huge single playlists in memory: 32 MB RAM. Already worked around by queueing large lists in chunks.

## Suggested order

1. Battery: honest charging display and capacity now. The discharge measurement can run in the background over a day of normal use.
2. Resume after switching off: the biggest everyday gap.
3. Sleep timer, Sound Check, clicker and contrast: cheap, and all in one Settings pass.
4. Navidrome sync script: makes keeping the iPod up to date painless.
5. Then whatever you miss most from section 3.

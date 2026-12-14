# Installing the custom Rockbox on the iPod 4G (iFlash)

Nothing in this guide has been run yet. Steps marked **⚠️ This step changes the iPod** write to it. Everything else only reads.

**Who runs what:** the `sudo` commands need your Mac password, so you run those in Terminal yourself. Claude won't run anything that writes to the iPod without asking first, and can walk you through each step and read the output with you.

## Your iPod already has Rockbox (checked 2026-12-13)

"EVAN'S IPOD" is FAT32 (128 GB, 512-byte blocks) and already runs Rockbox 4.0, so the Rockbox bootloader is installed. **Steps 3–4 (ipodpatcher) are not needed.** Installing our version only replaces files:

1. **Done:** the current `.rockbox` folder and `Playlists` are backed up to `~/ipod-backup/rockbox-4.0/` (checked identical).
2. ⚠️ **Changes the iPod:** remove the old database (it was built with different artist rules) and unpack our package over `.rockbox`:
   ```sh
   cd "/Volumes/EVAN'S IPOD"
   rm -f .rockbox/database_*.tcd
   unzip -o /Users/evalaw/Projects/ipod-ui/rockbox/build-ipod4g/rockbox.zip
   cd /Users/evalaw/Projects/ipod-ui
   ```
   Your settings (`config.cfg`), music and playlists stay. The playlists' `/<HDD0>/` paths are understood.
3. Eject (`diskutil eject "/Volumes/EVAN'S IPOD"`), unplug, and reset (hold Menu + Select). Music shows "Updating Library" while the database is rebuilt.

**To go back to Rockbox 4.0:** in disk mode, replace the folder with the backup: `rsync -a --delete ~/ipod-backup/rockbox-4.0/.rockbox/ "/Volumes/EVAN'S IPOD/.rockbox/"`.

The full guide below is for an iPod without Rockbox.

## What you need

| Item | Path |
|---|---|
| Install package (firmware, codecs, fonts) | `/Users/evalaw/Projects/ipod-ui/rockbox/build-ipod4g/rockbox.zip` (4.5 MB) |
| Bootloader (built from our source) | `/Users/evalaw/Projects/ipod-ui/tools/bootloader-ipod4g.ipod` (51 KB) |
| Installer tool (macOS arm64) | `/Users/evalaw/Projects/ipod-ui/tools/ipodpatcher` |
| iPod, USB cable, and an hour | Charge the iPod first (above 50%). |

Set up one shell for the whole guide:

```sh
cd /Users/evalaw/Projects/ipod-ui
mkdir -p ~/ipod-backup
```

## What will change on the iPod

1. **Bootloader (⚠️ firmware partition).** `ipodpatcher` appends the Rockbox bootloader to Apple's firmware image (OSOS) in the hidden firmware partition. Apple's firmware stays inside it. This is the only risky write.
2. **Files (⚠️ data partition).** You unzip the package into a hidden `.rockbox` folder at the iPod's root. Your music and other files are not touched.

## What is reversible

| Change | How to undo |
|---|---|
| Files in `.rockbox` | Delete the folder (and, if the bootloader is still installed, the iPod then fails to boot Rockbox, see Recovery). |
| Bootloader | `ipodpatcher -d` removes it. Or write back the firmware partition backup with `-w`. |
| Everything, as a last resort | Restore the iPod with iTunes/Finder. **This erases the iPod** and makes it a Mac (HFS+) iPod, which Rockbox cannot use. |

## Before you start

### 1. Check the format (read-only)

Rockbox only works on a FAT32 ("Windows") iPod. A Mac-formatted (HFS+) iPod will not work. (`rockbox/manual/getting_started/installation.tex`, "File system format".)

Plug in the iPod, then:

```sh
diskutil list external physical
```

Find the iPod: a small disk with a tiny first partition (about 40-80 MB, type `Apple_partition_scheme` or none) followed by a big data partition. Note its name, for example `disk4`. Then:

```sh
diskutil info disk4s2 | grep -E "File System Personality|Type \(Bundle\)|Partition Type|Total Size"
```

- `MS-DOS FAT32` (`DOS_FAT_32`): good, continue.
- `Journaled HFS+` (`Apple_HFS`): not usable, see "If it is HFS+" below.

These commands only read. Do not use any `diskutil erase*`, `partition*` or `unmount*` command on the wrong disk.

Also run `diskutil info disk4 | grep -E "Block Size|Total Size"` and write down the numbers (iFlash cards normally report 512-byte blocks).

**iFlash note (not yet confirmed):** the Rockbox docs say nothing iFlash-specific. Before step 4, check the iFlash maker's notes for the 4th-generation iPod (card size limits, required format). Large cards usually work with Rockbox, but the Apple firmware (the fallback in Recovery) may have its own limits.

**If it is HFS+:** the usual route is a restore on a Windows PC with iTunes, which formats the iPod as FAT32. This **erases everything on the iPod**. A Mac-only route exists (rewrite the partition table with `dd`, then `newfs_msdos -F 32`; see https://www.rockbox.org/wiki/IpodConversionToFAT32), but a wrong disk name there can erase a Mac disk. Stop and ask Claude to go through it with you instead of doing it alone. Do not continue with this guide until the check above shows FAT32.

### 2. Back up the iPod's files

```sh
rsync -a --exclude '.Spotlight-V100' --exclude '.fseventsd' /Volumes/IPODNAME/ ~/ipod-backup/files/
```

Replace `IPODNAME` with the volume name shown in Finder. This reads the iPod only. It needs as much free space on the Mac as the iPod has in use (check with `df -h /Volumes/IPODNAME`). If the iPod only holds music you also have in Navidrome, you can skip this step.

### 3. Back up the firmware partition (read-only on the iPod)

This is the safety net. Put the iPod in **disk mode** first (see "Key combos"), eject its data volume in Finder (eject, do not unplug), then:

```sh
sudo tools/ipodpatcher --scan
```

Check that exactly one iPod is listed and note its device (for example `/dev/disk4`). Then:

```sh
sudo tools/ipodpatcher /dev/disk4 -r ~/ipod-backup/firmware-partition.bin
sudo tools/ipodpatcher /dev/disk4 -rf ~/ipod-backup/apple-os.ipod
ls -l ~/ipod-backup
```

- `-r` copies the whole firmware partition (tens of MB) into a file. `-rf` saves just the firmware image.
- The files must not be empty. Keep them safe; copy them to another disk or cloud as well.
- `ipodpatcher` opens the raw disk, so it needs `sudo`. If macOS blocks it ("Operation not permitted"), give your terminal app **Full Disk Access** in System Settings > Privacy & Security and retry.

## Install

### 4. ⚠️ This step changes the iPod: install the bootloader

With the iPod in disk mode and the data volume ejected (not unplugged):

```sh
sudo tools/ipodpatcher /dev/disk4 -a tools/bootloader-ipod4g.ipod
```

What it does: reads the firmware partition, appends our bootloader to Apple's OSOS image, and fixes the entry point. It also unmounts the data volume itself. Expected last line: `[INFO] Bootloader ... written to device.` If you see `[ERR]` anything, stop and read "Recovery"; do not retry blindly.

Do not unplug the iPod during the write.

### 5. ⚠️ This step changes the iPod: copy the Rockbox files

Unplug and replug the iPod (or let it remount), then:

```sh
cd /Volumes/IPODNAME && unzip -o /Users/evalaw/Projects/ipod-ui/rockbox/build-ipod4g/rockbox.zip
ls -a /Volumes/IPODNAME/.rockbox/rockbox.ipod
cd /Users/evalaw/Projects/ipod-ui
```

The zip contains a single top-level `.rockbox/` folder; it must end up at the root of the iPod, not inside another folder. `rockbox.ipod` must be at `/Volumes/IPODNAME/.rockbox/rockbox.ipod`.

### 6. ⚠️ This step changes the iPod: music and playlists (optional now)

Music can go anywhere; use `/Volumes/IPODNAME/Music`. Playlists (`.m3u` / `.m3u8`) go in `/Volumes/IPODNAME/Playlists`.

```sh
rsync -rtv --modify-window=2 --exclude '._*' --exclude '.DS_Store' MUSIC_FOLDER/ /Volumes/IPODNAME/Music/
```

`MUSIC_FOLDER` is wherever your Navidrome library's files live (the folder Navidrome scans), on this Mac or mounted from the server. Copying from Navidrome is its own small task. Tags should come along with the files, since Rockbox reads them straight from the files.

macOS litters FAT drives with `._*` files, `.DS_Store`, `.Spotlight-V100`, `.fseventsd` and `.Trashes`. Rockbox ignores hidden files when building its database, but they waste space and can show up as bogus entries in the file browser. Clean up before ejecting:

```sh
dot_clean -m /Volumes/IPODNAME
rm -rf /Volumes/IPODNAME/.Spotlight-V100 /Volumes/IPODNAME/.fseventsd /Volumes/IPODNAME/.Trashes
touch /Volumes/IPODNAME/.metadata_never_index
```

(Only delete those names, at the iPod root.)

### 7. Eject and boot

```sh
diskutil eject /Volumes/IPODNAME
```

Unplug once the eject has finished. Then reset: hold **Menu + Select** for about 6 seconds until the screen goes blank, then release. The iPod restarts into the Rockbox bootloader.

## First boot

1. The bootloader screen shows "Rockbox boot loader", the version and "Loading Rockbox...", then our interface appears.
2. Music shows **Updating Library** with the folder count. This is the one-time database build. How long it takes is a guess until we measure it (perhaps a minute per 1,000 songs on the 80 MHz CPU). Leave it alone and keep it charged. Please note the time; it's one of the checks still to do on the device.
3. When it finishes, Music turns into the normal menu. Later boots reuse the database. After you add music over USB, unplug the iPod and it rescans automatically.

## Key combos (iPod 4G)

Sources: `rockbox/manual/getting_started/installation.tex`, `rockbox/bootloader/ipod.c`.

| Goal | Keys |
|---|---|
| Reset (hard reset) | Hold **Menu + Select** about 6 s |
| Apple Disk Mode | Reset, then immediately hold **Select + Play** until the "Disk Mode" screen shows |
| Boot Apple firmware | Reset, then hold **Menu** during boot (or hold switch ON at boot) |
| Boot Rockbox | Normal reset/power on |

If `.rockbox/rockbox.ipod` (or `rockbox.ipod` in the root) is missing, the bootloader loads whatever Rockbox it finds appended to the firmware (none, by our install), so it shows "Error! Can't load rockbox.ipod" and stops. Nothing is damaged; hold Menu to reach Apple's firmware, or enter disk mode and copy the file.

## Recovery

Work from the least to the most drastic.

1. **Frozen or odd screen:** reset (Menu + Select).
2. **Rockbox will not start (error or black screen):** reset and hold **Menu** to boot Apple's firmware. If that works, only the files are wrong; copy `rockbox.zip` again.
3. **Computer cannot see the iPod:** reset, then hold **Select + Play** for disk mode.
4. **Remove the bootloader (back to stock behaviour):** disk mode, eject the volume, then `sudo tools/ipodpatcher /dev/disk4 -d`. Apple firmware boots again. The `.rockbox` folder can stay or go.
5. **Restore the firmware partition backup:** disk mode, then `sudo tools/ipodpatcher /dev/disk4 -w ~/ipod-backup/firmware-partition.bin`. This puts the partition back exactly as it was before step 4. Only write a file you made from this same iPod.
6. **Last resort:** restore with iTunes/Finder. **This erases the iPod** and formats it HFS+ (use Windows iTunes if you want it FAT32 again).

## Keeping the iPod and Navidrome in step

One command compares the iPod with the Navidrome share and copies whatever is missing, in both directions. It **only adds**: nothing on the iPod or the server is ever overwritten or deleted. Every copy is checked byte for byte against its original.

1. Connect the server's music share: Finder → Network → MEDIAPI → music (it mounts at `/Volumes/music`).
2. Plug in the iPod (it mounts as `/Volumes/EVAN'S IPOD`; the tool waits up to 2 minutes for it).
3. See what would happen (changes nothing):
   ```sh
   cd /Users/evalaw/Projects/ipod-ui
   tools/.venv/bin/python tools/ipod_sync.py
   ```
4. Do it, and eject the iPod at the end:
   ```sh
   tools/.venv/bin/python tools/ipod_sync.py --apply --eject
   ```

- New Navidrome songs go to the iPod as `Music/Songs/Artist - Title.flac` (your existing naming). If a different version already has that name, the album is added in brackets.
- Songs that exist only on the iPod go to the server as `Artist/Album (Year)/NN Title.ext`. Duplicate extras on the iPod are not copied.
- `--no-to-server` or `--no-to-ipod` limits it to one direction.
- macOS writes a 4 KB `._` file beside every file it saves to the server or iPod. The tool removes the ones it caused on the server; on the iPod they're left, because Rockbox ignores names starting with ".".
- Each run writes a report folder under `reports/` with what was compared and copied.
- After you unplug, the iPod shows "Updating Library" briefly while it picks up new songs.
- Add `--lyrics` to also fetch timed lyrics (from lrclib.net) for new songs on both sides: `tools/.venv/bin/python tools/ipod_sync.py --apply --lyrics --eject`. It only adds `.lrc` files; your song list (artist, title, album, length) is sent to lrclib.net.

## Updating later

Build a new firmware, then replace the file only:

```sh
cd /Users/evalaw/Projects/ipod-ui/rockbox/build-ipod4g
export PATH=/Users/evalaw/Projects/ipod-ui/toolchain/bin:$PATH
make -j8
cp rockbox.ipod /Volumes/IPODNAME/.rockbox/rockbox.ipod
diskutil eject /Volumes/IPODNAME
```

The bootloader prefers `.rockbox/rockbox.ipod` on the disk, so the bootloader never needs re-installing. Interface changes only need `rockbox.ipod`. If a change touched codecs, plugins or fonts, unzip a fresh `rockbox.zip` (`make zip`) over `.rockbox` instead. After you eject and unplug, reset the iPod (Menu + Select) to start the new build; Rockbox also notices a changed `rockbox.ipod` after USB and offers to reboot. If a new build crashes at boot, reset, hold Menu to reach Apple firmware, or copy the old `rockbox.ipod` back in disk mode.

#!/bin/sh
# Builds tools/iPodSim.app around the current simulator binary so it can be
# opened like a normal Mac app (and driven by screen-control tools).
# Run after each simulator rebuild:  sh ~/Projects/ipod-ui/tools/make-simapp.sh
# Add MUTE=1 in front to silence the simulator (audio still plays, unheard).
# Add SIMDISK=/path/to/folder to use another simulated disk (e.g. a big test library).
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/tools/iPodSim.app"
mkdir -p "$APP/Contents/MacOS"
cp "$ROOT/rockbox/build-sim/rockboxui" "$APP/Contents/MacOS/iPodSim"
MUTE_ENV=""
# Add SCRIPT=/path/to/steps.txt to run a test script (see newui.c script_button).
SCRIPT_ENV=""
[ -n "${SCRIPT:-}" ] && SCRIPT_ENV="<key>NEWUI_SIM_SCRIPT</key><string>$SCRIPT</string>"
[ "${MUTE:-0}" = 1 ] && MUTE_ENV="<key>SDL_AUDIODRIVER</key><string>dummy</string>"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.ipodui.simulator</string>
<key>CFBundleName</key><string>iPodSim</string>
<key>CFBundleExecutable</key><string>iPodSim</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppSleepDisabled</key><true/>
<key>LSAppNapIsDisabled</key><true/>
<key>LSEnvironment</key><dict>
  <key>ROCKBOX_SIM_ROOT</key><string>${SIMDISK:-$ROOT/rockbox/build-sim/simdisk}</string>
  <key>NEWUI_DEBUG_LOG</key><string>$ROOT/sim-keys.log</string>
  $SCRIPT_ENV
  $MUTE_ENV
</dict>
</dict></plist>
PLIST
echo "Built $APP"

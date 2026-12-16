#!/bin/sh
# Builds the Mac app on this Mac and puts it in Applications. Nothing is uploaded anywhere.
#   sh tools/mac-build-here.sh            (pulls the newest code first)
# Needs: uv (~/.local/bin/uv). The first run makes .venv with Python 3.12 and the build packages.
set -e
cd "$(dirname "$0")/.."
UV="$HOME/.local/bin/uv"

git pull -q --ff-only || echo "(couldn't pull; building the code that's here)"

if [ ! -x .venv/bin/python ]; then
  "$UV" venv -q -p 3.12 .venv
fi
grep -E '^(pywebview|pillow|pyinstaller|tzdata|zstandard)==' tools/build-requirements.txt > build-mac-requirements.txt
"$UV" pip install -q -p .venv/bin/python -r build-mac-requirements.txt certifi
rm -f build-mac-requirements.txt

# the app icon (.icns from app/icon.png)
set_dir=build/mac-icon/UltraFrontEnd.iconset
mkdir -p "$set_dir"
for s in 16 32 128 256 512; do
  sips -z $s $s app/icon.png --out "$set_dir/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z $d $d app/icon.png --out "$set_dir/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$set_dir" -o build/mac-icon/UltraFrontEnd.icns

echo "MAC_BUILD = $(git rev-list --count HEAD)" > mac_build.py
.venv/bin/python -m PyInstaller --noconfirm --clean --log-level WARN "Ultra Front End-mac.spec"
test -d "dist/Ultra Front End.app"

# swap it into Applications (the old copy is kept until the new one is in place)
osascript -e 'quit app "Ultra Front End"' >/dev/null 2>&1 || true
sleep 2
pkill -f "Ultra Front End.app/Contents/MacOS" 2>/dev/null || true
sleep 1
APP="/Applications/Ultra Front End.app"
OLD="$HOME/Library/Caches/ultra-front-end-previous.app"
rm -rf "$OLD"
[ -d "$APP" ] && mv "$APP" "$OLD"
if ditto "dist/Ultra Front End.app" "$APP"; then
  rm -rf "$OLD"
else
  rm -rf "$APP"; [ -d "$OLD" ] && mv "$OLD" "$APP"
  echo "Couldn't put the new app in Applications; the old one is back." >&2
  exit 1
fi
echo "Installed build $(git rev-list --count HEAD) ($(git log -1 --format=%h))"
[ "$1" = "--open" ] && open "$APP"
exit 0

#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ROOT"

swift build -c release --product Liuqin120HzProbe

DIST="$ROOT/dist"
APP="$DIST/Liuqin120HzProbe.app"
ARCH=$(uname -m)
ZIP="$DIST/Liuqin120HzProbe-macos-$ARCH.zip"
rm -rf "$APP" "$ZIP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ROOT/.build/release/Liuqin120HzProbe" "$APP/Contents/MacOS/Liuqin120HzProbe"
cp "$ROOT/Resources/Info.plist" "$APP/Contents/Info.plist"
chmod 755 "$APP/Contents/MacOS/Liuqin120HzProbe"

if command -v codesign >/dev/null 2>&1; then
    codesign --force --deep --sign - "$APP" >/dev/null
fi

ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
echo "app: $APP"
echo "zip: $ZIP"

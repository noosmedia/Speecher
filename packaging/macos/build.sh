#!/usr/bin/env bash
# Baut Speecher.app und eine DMG-Datei (macOS, Apple-Prozessor).
#
#   packaging/macos/build.sh <pfad/zu/whisper-cli> <python-mit-gi-und-pyinstaller>
set -euo pipefail

HIER="$(cd "$(dirname "$0")" && pwd)"
QUELLE="$(cd "$HIER/../.." && pwd)"
export SPEECHER_WHISPER_BIN="$1"
PYTHON="$2"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$QUELLE/speecher.py")"
DIST="$QUELLE/dist"
mkdir -p "$DIST"

cd "$QUELLE"
"$PYTHON" -m PyInstaller --noconfirm --distpath dist-mac --workpath build-mac \
    packaging/macos/speecher.spec

# ohne Entwicklerkonto: Ad-hoc-Signatur (Apple-Prozessoren starten nur signierte Programme)
codesign --force --deep --sign - dist-mac/Speecher.app
codesign --verify --deep --strict dist-mac/Speecher.app

STAGE="$(mktemp -d)"
cp -R dist-mac/Speecher.app "$STAGE/"
ln -s /Applications "$STAGE/Programme"
for versuch in 1 2 3; do   # hdiutil meldet auf Build-Rechnern manchmal „Resource busy“
    hdiutil create -volname "Speecher $VERSION" -srcfolder "$STAGE" -ov -format UDZO \
        "$DIST/Speecher-$VERSION-macos-arm64.dmg" && break
    sleep 5
done
test -f "$DIST/Speecher-$VERSION-macos-arm64.dmg"
rm -rf "$STAGE"
ls -lh "$DIST"

#!/usr/bin/env bash
# Baut Speecher für Linux als AppImage und als .deb-Paket.
#
#   packaging/linux/build.sh <whisper-bin-ordner>
#
# <whisper-bin-ordner> enthält whisper-cli und die .so-Dateien einer
# übertragbaren whisper.cpp-Version (siehe packaging/linux/build-whisper.sh).
# appimagetool wird bei Bedarf heruntergeladen (oder APPIMAGETOOL=<pfad> setzen).
#
# Ergebnis: dist/Speecher-<Version>-x86_64.AppImage und dist/speecher_<Version>_amd64.deb
set -euo pipefail

HIER="$(cd "$(dirname "$0")" && pwd)"
QUELLE="$(cd "$HIER/../.." && pwd)"
WHISPER_BIN="$(cd "${1:?Bitte den Ordner mit whisper-cli angeben}" && pwd)"
DIST="$QUELLE/dist"
ARBEIT="$(mktemp -d)"
trap 'rm -rf "$ARBEIT"' EXIT
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$QUELLE/speecher.py")"

if [ -z "${APPIMAGETOOL:-}" ]; then
    APPIMAGETOOL="$ARBEIT/appimagetool-x86_64.AppImage"
    curl -fsSL -o "$APPIMAGETOOL" \
        https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod +x "$APPIMAGETOOL"
fi

echo "Speecher $VERSION wird gebaut …"
mkdir -p "$DIST"

# ---------- gemeinsame Dateien ----------
kopiere_app() {   # $1 = Zielordner (…/share/speecher)
    install -d "$1/whisper"
    install -m 0644 "$QUELLE/speecher.py" "$QUELLE/selbsttest.py" "$QUELLE/speecher_update.py" \
        "$QUELLE/speecher.svg" \
        "$QUELLE/jfk.wav" "$1/"
    install -m 0755 "$WHISPER_BIN/whisper-cli" "$1/whisper/"
    for f in "$WHISPER_BIN"/*.so*; do
        cp -P "$f" "$1/whisper/"
    done
}

DESKTOP='[Desktop Entry]
Type=Application
Name=Speecher
GenericName=Diktieren
Comment=Lokales Diktieren mit animierter Pille – Text landet dort, wo der Cursor steht
Exec=speecher
Icon=speecher
Terminal=false
Categories=Utility;Accessibility;AudioVideo;
Keywords=Speecher;Diktat;Diktieren;Sprache;Spracherkennung;Whisper;Mikrofon;Dictation;Speech;'

# ---------- .deb ----------
DEB="$ARBEIT/deb"
kopiere_app "$DEB/usr/share/speecher"
install -d "$DEB/usr/bin" "$DEB/usr/share/applications" \
           "$DEB/usr/share/icons/hicolor/scalable/apps" "$DEB/usr/share/icons/hicolor/256x256/apps" \
           "$DEB/usr/share/doc/speecher" "$DEB/DEBIAN"
cat > "$DEB/usr/bin/speecher" <<'EOF'
#!/bin/sh
export SPEECHER_START=/usr/bin/speecher
exec /usr/bin/python3 /usr/share/speecher/speecher.py "$@"
EOF
chmod 0755 "$DEB/usr/bin/speecher"
printf '%s\n' "$DESKTOP" > "$DEB/usr/share/applications/speecher.desktop"
chmod 0644 "$DEB/usr/share/applications/speecher.desktop"
install -m 0644 "$QUELLE/speecher.svg" "$DEB/usr/share/icons/hicolor/scalable/apps/speecher.svg"
install -m 0644 "$QUELLE/speecher.png" "$DEB/usr/share/icons/hicolor/256x256/apps/speecher.png"
install -m 0644 "$QUELLE/LICENSE" "$DEB/usr/share/doc/speecher/copyright"
install -m 0644 "$QUELLE/THIRD_PARTY.md" "$DEB/usr/share/doc/speecher/THIRD_PARTY.md"
GROESSE_KB="$(du -sk "$DEB/usr" | cut -f1)"
cat > "$DEB/DEBIAN/control" <<EOF
Package: speecher
Conflicts: diktat
Replaces: diktat
Version: $VERSION
Section: utils
Priority: optional
Architecture: amd64
Installed-Size: $GROESSE_KB
Depends: python3, python3-gi, python3-gi-cairo, python3-cairo, gir1.2-gtk-3.0, pulseaudio-utils, xdotool, x11-utils, dconf-cli, libglib2.0-bin, xdg-utils, libgomp1, libstdc++6
Recommends: gir1.2-xapp-1.0
Maintainer: Speecher <https://github.com/noosmedia/Speecher>
Homepage: https://github.com/noosmedia/Speecher
Description: Lokales Diktieren mit animierter Pille
 Tastenkombination drücken, sprechen, nochmal drücken: Der Text wird mit
 whisper.cpp lokal erkannt und dort eingefügt, wo der Cursor steht.
 Symbol neben der Uhr, Einstellungen für Tastenkombination, Mikrofon,
 Sprache und Modell. Gebaut für Linux Mint (Cinnamon, X11).
EOF
fakeroot dpkg-deb --build --root-owner-group "$DEB" "$DIST/speecher_${VERSION}_amd64.deb" >/dev/null
echo "  .deb fertig"

# ---------- AppImage ----------
APPDIR="$ARBEIT/Speecher.AppDir"
kopiere_app "$APPDIR/usr/share/speecher"
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HIER="$(dirname "$(readlink -f "$0")")"
export SPEECHER_WHISPER="$HIER/usr/share/speecher/whisper/whisper-cli"
exec /usr/bin/python3 "$HIER/usr/share/speecher/speecher.py" "$@"
EOF
chmod 0755 "$APPDIR/AppRun"
printf '%s\n' "$DESKTOP" | sed 's/^Exec=.*/Exec=AppRun/' > "$APPDIR/speecher.desktop"
install -m 0644 "$QUELLE/speecher.svg" "$APPDIR/speecher.svg"
install -m 0644 "$QUELLE/speecher.png" "$APPDIR/.DirIcon"
ARCH=x86_64 "$APPIMAGETOOL" --appimage-extract-and-run --no-appstream \
    "$APPDIR" "$DIST/Speecher-${VERSION}-x86_64.AppImage" >"$ARBEIT/appimagetool.log" 2>&1 \
    || { cat "$ARBEIT/appimagetool.log"; exit 1; }
chmod 0755 "$DIST/Speecher-${VERSION}-x86_64.AppImage"
echo "  AppImage fertig"

ls -lh "$DIST"

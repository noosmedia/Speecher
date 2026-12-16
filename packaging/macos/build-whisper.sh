#!/usr/bin/env bash
# Baut whisper-cli für macOS (Apple-Prozessor, mit Metal) als einzelne Datei.
#
#   packaging/macos/build-whisper.sh <zielordner>
set -euo pipefail

WHISPER_VERSION="v1.9.6"
WHISPER_COMMIT="96ec4d9823e9d0211944172da35f9f29134af990"
ZIEL="$(mkdir -p "${1:?Bitte einen Zielordner angeben}" && cd "$1" && pwd)"
ARBEIT="$(mktemp -d)"
trap 'rm -rf "$ARBEIT"' EXIT

git -c advice.detachedHead=false clone --depth 1 --branch "$WHISPER_VERSION" \
    https://github.com/ggml-org/whisper.cpp "$ARBEIT/whisper.cpp"
test "$(git -C "$ARBEIT/whisper.cpp" rev-parse HEAD)" = "$WHISPER_COMMIT"

cmake -S "$ARBEIT/whisper.cpp" -B "$ARBEIT/build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_OSX_ARCHITECTURES=arm64 \
    -DCMAKE_OSX_DEPLOYMENT_TARGET=12.0 \
    -DBUILD_SHARED_LIBS=OFF \
    -DGGML_NATIVE=OFF \
    -DGGML_METAL=ON \
    -DGGML_METAL_EMBED_LIBRARY=ON \
    -DWHISPER_SDL2=OFF \
    -DWHISPER_BUILD_TESTS=OFF
cmake --build "$ARBEIT/build" --config Release -j "$(sysctl -n hw.ncpu)" --target whisper-cli

cp "$ARBEIT/build/bin/whisper-cli" "$ZIEL/"
otool -L "$ZIEL/whisper-cli"

#!/usr/bin/env bash
# Baut eine übertragbare whisper.cpp-Version (läuft auf jedem x86_64-Prozessor,
# wählt zur Laufzeit die schnellste CPU-Variante).
#
#   packaging/linux/build-whisper.sh <zielordner>
#
# Danach liegen whisper-cli und die .so-Dateien in <zielordner>.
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
    -DBUILD_SHARED_LIBS=ON \
    -DGGML_NATIVE=OFF \
    -DGGML_BACKEND_DL=ON \
    -DGGML_CPU_ALL_VARIANTS=ON \
    -DGGML_OPENMP=ON \
    -DWHISPER_SDL2=OFF \
    -DWHISPER_BUILD_TESTS=OFF \
    -DCMAKE_BUILD_RPATH='$ORIGIN'
cmake --build "$ARBEIT/build" --config Release -j "$(nproc)"

cp -P "$ARBEIT/build/bin/whisper-cli" "$ARBEIT"/build/bin/*.so* "$ZIEL/"
ls -l "$ZIEL"

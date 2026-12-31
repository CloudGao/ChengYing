#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3.11 -m venv .venv
if [ "$(uname)" = Darwin ]; then
    test "$(uname -m)" = arm64
    export MACOSX_DEPLOYMENT_TARGET=14.4
    export CMAKE_ARGS="-DGGML_METAL=ON -DCMAKE_OSX_ARCHITECTURES=arm64"
    .venv/bin/python -m pip install --require-hashes --only-binary=:all: --no-binary=llama-cpp-python -r macos.lock
    if [ -z "${CHENGYING_LIBMPV:-}" ]; then
        CHENGYING_LIBMPV="$(brew --prefix mpv)/lib/libmpv.2.dylib"
    fi
    export DYLD_FALLBACK_LIBRARY_PATH="$(dirname "$CHENGYING_LIBMPV"):/usr/local/lib:/usr/lib"
else
    .venv/bin/python -m pip install PySide6-Essentials python-mpv av numpy opencv-python-headless pysubs2 pytest cryptography faster-whisper torch llama-cpp-python
fi
.venv/bin/python assets.py --manifest-only
.venv/bin/python -c 'import mpv; print(mpv.MPV(vo="null").mpv_version)'

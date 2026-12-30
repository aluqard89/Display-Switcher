#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "Usage: $0 DOWNLOAD_DIRECTORY APPIMAGETOOL RUNTIME_X86_64" >&2
    exit 2
fi
cd "$(dirname "$0")"
if [[ ! -f licenses/python-standalone/PYTHON.json || ! -d licenses/qt || ! -f licenses/appimage-runtime/LICENSE.libfuse.txt ]]; then
    echo "Use the AppImage source archive from the v0.5 release (it includes the third-party notices)." >&2
    exit 2
fi
INPUT="$(realpath "$1")"
TOOL="$(realpath "$2")"
RUNTIME="$(realpath "$3")"
PY='cpython-3.12.16+20261208-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz'
QT='PySide6_Essentials-6.8.3-cp39-abi3-manylinux_2_28_x86_64.whl'
SH='shiboken6-6.8.3-cp39-abi3-manylinux_2_28_x86_64.whl'
printf '%s  %s\n' 540c6895268822c90e4e285ce22badfce6846c3b36cf8aef62be97cd081a6b0b "$INPUT/$PY" fd57fa0c886ef99b3844173322c0023ec77cc946a0c9a0cdfbc2ac5c511053c1 "$INPUT/$QT" 295a003466ca2cccf6660e2f2ceb5e6cef4af192a48a196a32d46b6f0c9ec5cb "$INPUT/$SH" 617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46 "$RUNTIME" | sha256sum -c -
TEMP="$(mktemp -d)"
trap 'rm -rf "$TEMP"' EXIT
tar -xzf "$INPUT/$PY" -C "$TEMP"
"$TEMP/python/bin/python3.12" -m pip install --no-index --no-deps --no-compile --target "$TEMP/wheels" "$INPUT/$QT" "$INPUT/$SH"
PYSIDE_DIR="$TEMP/wheels" ./build-appimage.sh "$TEMP/python" "$TOOL" "$RUNTIME"

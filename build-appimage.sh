#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
cd "$(dirname "$0")"
PYROOT="$(realpath "$1")"
APPIMAGETOOL="$(realpath "$2")"
RUNTIME="$(realpath "$3")"
# Portable Python 3.12 root with bin/python3.12 and lib/python3.12.
# AppImage tool may be its extracted squashfs-root/AppRun.
OUT="${OUTPUT:-$PWD/../DisplaySwitcher-0.5-x86_64.AppImage}"
APPDIR="$(mktemp -d)"
trap 'rm -rf "$APPDIR"' EXIT
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib/python3.12/site-packages" "$APPDIR/usr/share/display-switcher"
cp -L "$PYROOT/bin/python3.12" "$APPDIR/usr/bin/"
cp -a "$PYROOT/lib/libpython3.12.so"* "$PYROOT/lib/libpython3.so" "$APPDIR/usr/lib/"
tar -C "$PYROOT/lib/python3.12" --exclude=site-packages --exclude=__pycache__ --exclude=ensurepip -cf - . | tar -C "$APPDIR/usr/lib/python3.12" -xf -
if [ -n "${PYSIDE_DIR:-}" ]; then
  cp -a "$PYSIDE_DIR/PySide6" "$PYSIDE_DIR/shiboken6" "$PYSIDE_DIR/"*.dist-info "$APPDIR/usr/lib/python3.12/site-packages/"
else
  "$PYROOT/bin/python3.12" -m pip install --no-compile --target "$APPDIR/usr/lib/python3.12/site-packages" PySide6-Essentials==6.8.3
fi
# Prune unrelated development assets; retain all Qt libraries and platform plugins.
PYSIDE="$APPDIR/usr/lib/python3.12/site-packages/PySide6"
rm -rf "$PYSIDE/Qt/qml" "$PYSIDE/Qt/translations" "$PYSIDE/include" "$PYSIDE/examples" "$PYSIDE/typesystems" "$PYSIDE/doc" "$PYSIDE/scripts"
find "$PYSIDE" -maxdepth 1 -name '*.pyi' -delete
cp main.py backend.py profiles.py diagnostics.py controller.py demo.txt icon.png README.md THIRD_PARTY.md LICENSE "$APPDIR/usr/share/display-switcher/"
# These optional extensions are unused by Display Switcher and not distributed.
rm -f "$APPDIR"/usr/lib/python3.12/lib-dynload/_dbm.*.so "$APPDIR"/usr/lib/python3.12/lib-dynload/_tkinter.*.so
# Prevent build-time bytecode and environment-specific artifacts in the package.
find "$APPDIR" -type d -name __pycache__ -prune -exec rm -rf {} +
cp -r licenses docs "$APPDIR/usr/share/display-switcher/"
cp icon.png "$APPDIR/displayswitcher.png"
ln -s displayswitcher.png "$APPDIR/.DirIcon"
cat > "$APPDIR/displayswitcher.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Display Switcher
Comment=Switch KDE Wayland display profiles
Exec=displayswitcher
Icon=displayswitcher
Categories=Utility;
Terminal=false
EOF
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
unset PYTHONHOME PYTHONPATH QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH QML_IMPORT_PATH QML2_IMPORT_PATH
export PYTHONNOUSERSITE=1
if [ "${XDG_SESSION_TYPE:-}" = wayland ] && [ -n "${WAYLAND_DISPLAY:-}" ] && [ -z "${QT_QPA_PLATFORM:-}" ]; then
  export QT_QPA_PLATFORM='wayland;xcb'
fi
exec "$HERE/usr/bin/python3.12" -s "$HERE/usr/share/display-switcher/main.py" "$@"
EOF
chmod +x "$APPDIR/AppRun"
ln -s ../../AppRun "$APPDIR/usr/bin/displayswitcher"
chmod -R a+rX "$APPDIR"
ARCH=x86_64 "$APPIMAGETOOL" --no-appstream --runtime-file "$RUNTIME" "$APPDIR" "$OUT"
chmod +x "$OUT"

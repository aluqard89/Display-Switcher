# Display Switcher 0.5 — third-party notices and corresponding source

The Display Switcher application (Python files, documentation, and build scripts) is GPL-3.0-only. The public AppImage bundles unmodified upstream Python 3.12.16 binaries and standard-library files from the pinned Python Build Standalone distribution; Qt for Python/PySide6 Essentials and Shiboken6 6.8.3 from the official PyPI Linux wheels; and the upstream AppImage Type 2 runtime. Third-party components retain their own licenses. Qt libraries are used under their open-source license terms (LGPL/GPL as applicable), not under a commercial license.

## Source and notices

The separate release asset **DisplaySwitcher-0.5-AppImage-source.tar.gz** contains our full application source, build scripts, the upstream source archives listed below, and original license notices and build metadata. It is not needed to run the application. The original source archives within that asset retain their own licenses; the application's LICENSE does not relicense them. Further exact dependency sources and checksums are recorded by the upstream projects. If a link becomes unavailable, please open an issue requesting the corresponding source.

| Component | Version / source | Notices |
|---|---|---|
| Application | GitHub tag v0.5; packaging follow-up in the separate source archive | LICENSE |
| CPython | [3.12.16](https://www.python.org/downloads/release/python-31216/) | licenses/python-standalone/LICENSE.cpython.txt |
| Python Build Standalone | [20261208, commit 36f883107d752dfa6bc5c01546d1765a617494d4](https://github.com/astral-sh/python-build-standalone/tree/36f883107d752dfa6bc5c01546d1765a617494d4) | licenses/python-standalone/; PYTHON.json and downloads.json give the exact linked dependencies, their versions, source URLs and checksums |
| Qt for Python / Shiboken | [6.8.3 source archive](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/) | licenses/qt/pyside-setup-everywhere-src-6.8.3/; LGPL-3 and GPL-3 |
| Qt | [6.8.3 module archives](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/); qtbase, qtdeclarative, qtwayland, qttools, qtsvg, qtquicktimeline, qtimageformats, qtshadertools and qtlanguageserver | licenses/qt/; full attribution records and license files in each original source archive |
| ICU | [73.2](https://github.com/unicode-org/icu/tree/release-73-2) | licenses/icu/LICENSE.icu-73.2.txt |
| AppImage Type 2 runtime | [fedfad51acc2860b2916a1eef32ba4a500ff31ef](https://github.com/AppImage/type2-runtime/tree/fedfad51acc2860b2916a1eef32ba4a500ff31ef), official upstream x86_64 runtime, SHA-256 617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46 | licenses/appimage-runtime/LICENSE.runtime.txt |
| libfuse | [3.15.0](https://github.com/libfuse/libfuse/releases/tag/fuse-3.15.0), statically linked and patched by upstream runtime build | licenses/appimage-runtime/LICENSE.libfuse.txt; upstream runtime patch in patches/libfuse/mount.c.diff |
| squashfuse | [0.5.2](https://github.com/vasi/squashfuse/tree/0.5.2) | licenses/appimage-runtime/LICENSE.squashfuse.txt |
| musl | [1.2.5](https://musl.libc.org/releases/) with [Alpine 1.2.5-r11 recipe and patches](https://github.com/alpinelinux/aports/tree/8999cf56154b9bd09c995f293d8dfd3aa8001e3a/main/musl) | licenses/appimage-runtime/LICENSE.musl.txt |
| zstd | [1.5.6](https://github.com/meta/zstd/tree/v1.5.6) with [Alpine 1.5.6-r2 recipe](https://github.com/alpinelinux/aports/tree/5c2ddf18f193dafdd25ae7391d96c7e30766eecd/main/zstd) | licenses/appimage-runtime/LICENSE.zstd.txt (BSD option) |
| zlib | [1.3.2](https://github.com/madler/zlib/tree/v1.3.2) with [Alpine 1.3.2-r1 recipe and patch](https://github.com/alpinelinux/aports/tree/c973d294927355eac1d2a6e97d86e41fbab8ffda/main/zlib) | licenses/appimage-runtime/LICENSE.zlib.txt |
| mimalloc | [2.1.7](https://github.com/microsoft/mimalloc/tree/v2.1.7) with [Alpine 2.1.7-r0 recipe and patch](https://github.com/alpinelinux/aports/tree/5a1a5dc3216a69e3cd66a57ee07cb5ef01b8be39/community/mimalloc2) | licenses/appimage-runtime/LICENSE.mimalloc.txt |

The upstream runtime build log is https://github.com/AppImage/type2-runtime/actions/runs/39320578745 (x86_64 chroot build). Its source bundle includes the upstream build scripts and the exact libfuse patch. You may rebuild the runtime with modified libraries as described in its BUILD.md, then supply the rebuilt runtime to the packaging script.

Qt's source archives include per-file licensing declarations and third-party attribution manifests; additional license details are at https://doc.qt.io/qt-6.8/licenses-used-in-qt.html . Relevant original license texts and attribution records are also carried under licenses/qt/. The extracted application can be modified and used with compatible replacement Qt/PySide libraries:
 
```sh
./DisplaySwitcher-0.5-x86_64.AppImage --appimage-extract
# Replace compatible libraries under squashfs-root/usr/lib/python3.12/site-packages/.
./squashfs-root/AppRun --demo --windowed
```

No restriction is imposed by the application on modifying, debugging or replacing the components. The project is distributed without warranty; check the original component licenses for their respective terms.

## Public packaging inputs

Verified SHA-256 values for the public binary inputs:

- Python: `cpython-3.12.16+20261208-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz` — `540c6895268822c90e4e285ce22badfce6846c3b36cf8aef62be97cd081a6b0b` ([release](https://github.com/astral-sh/python-build-standalone/releases/tag/20261208)).
- PySide6: `PySide6_Essentials-6.8.3-cp39-abi3-manylinux_2_28_x86_64.whl` — `fd57fa0c886ef99b3844173322c0023ec77cc946a0c9a0cdfbc2ac5c511053c1` ([PyPI](https://pypi.org/project/PySide6-Essentials/6.8.3/#files)).
- Shiboken: `shiboken6-6.8.3-cp39-abi3-manylinux_2_28_x86_64.whl` — `295a003466ca2cccf6660e2f2ceb5e6cef4af192a48a196a32d46b6f0c9ec5cb` ([PyPI](https://pypi.org/project/shiboken6/6.8.3/#files)).
- AppImage runtime: pinned SHA-256 above ([release](https://github.com/AppImage/type2-runtime/releases/tag/continuous)).

The public package is a packaging-only rebuild of the tested 0.5 application: same application source and same Python and Qt versions, clean official binary distributions, no development-environment files, additional notices, and unrelated optional Python database/Tk extensions omitted. The public build was tested with demo output, not on physical monitors. The application does not modify audio routing.

See `build-public-appimage.sh` for the pinned offline build procedure and `build-appimage.sh` for the underlying packaging recipe. The build tool itself is not distributed in the AppImage.

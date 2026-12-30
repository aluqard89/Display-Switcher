# Display Switcher 0.5 — KDE Plasma / Wayland

A controller-friendly Linux display profile switcher for desktop and couch gaming. This is the 0.5 public alpha, tested using simulated outputs and reported working on the author's CachyOS/KDE setup. Wider hardware compatibility is not yet verified. The project is licensed GPL-3.0-only. The application does not modify PipeWire, qpwgraph or audio routing.

![Display Switcher home screen in demo mode](docs/home.png)

## Getting started

**Public alpha download:** the GitHub release currently contains the application source. Run it from source with the steps below; a bundled AppImage will be made available separately after checking its third-party redistribution notices and build provenance.

1. If using a prebuilt AppImage, make it executable. Alternatively, run from source using the instructions below:
   ```bash
   chmod +x DisplaySwitcher-0.5-x86_64.AppImage
   ```
2. Launch it in KDE Plasma on Wayland (as your normal user, not root). Use `--windowed` for the first test.
3. On first run, **Display Setup** opens. Select two distinct connected outputs as PC and TV. This saves the selected roles without changing actual display settings. The app persists display identifiers and follows them when connector names change, provided KDE reports the same unique IDs. If a display is replaced or ambiguous, select the pair again.
4. Choose a preset. After the switch is verified, confirm the image within 15 seconds or the independent worker attempts to restore the previous settings.

For now the application supports two selected connected displays (one may be software-disabled). Any other active display must be disabled in KDE before applying a profile. It does not support arbitrary three-or-more-active-monitor layouts or saving extended layouts as custom profiles. Both outputs must remain physically connected and discoverable. TV Only disables the PC output in KDE, not the physical power supply.

## Built-in presets

On a compatible 1440p/180Hz monitor and 4K/120Hz TV, the original v0.3 profiles are retained:

| Profile | PC | TV | Shortcut key |
|---|---|---|---|
| Desktop | 1440p 180 Hz | 1440p 120 Hz | desktop |
| Gaming Performance | 1440p 120 Hz | 1440p 120 Hz | performance |
| Gaming Quality | 1440p 120 Hz | 4K 120 Hz, 150% scale by default | quality |
| TV Performance | Off | 1440p 120 Hz | tv-performance |
| TV Quality | Off | 4K 120 Hz | tv-only |
| TV Cinema | Off | 4K 60 Hz | tv-cinema |
| PC Only | 1440p 180 Hz | Off | pc-only |

For other display pairs, presets are derived from the native advertised modes. The comparison uses preferred resolutions, the best available common performance resolution up to 2560×1440, refresh rates near 120 Hz for gaming where possible, and near 60 Hz for cinema. TV Performance uses the best available TV resolution up to 1440p independently of PC. PC Only uses the fastest available refresh rate at the PC's preferred resolution. If no common resolution or refresh exists, different advertised modes may be chosen; the cards show actual planned values (rounded for readability). The quality clone's default TV scale is based on the relative widths, then may be adjusted in the main menu. Unavailable presets are disabled instead of forcing unsupported modes. Refresh and use Custom if needed. The 4K and 120 Hz labels are nominal; e.g. 119.88 Hz is normal.

**Custom**: select clone, PC Only or TV Only, advertised modes, individual scaling, primary display and clone direction. Name the profile, then Save only or Apply and save. Save only does not touch the live displays, so the profile still needs a confirmation test when applied. **My Profiles** lists named profiles for the selected pair, and permits applying, editing and deleting them. Each saved profile has a stable shortcut ID displayed in the list. Profiles follow screen identity, not transient mode IDs. Names can be entered with a keyboard; a default name is provided for controller-only users.

Version 0.5 removes the experimental timing option entirely, including the former `--force` flag. Only existing modes reported by KDE can be selected. Already-configured modes are not deleted or modified. If a desired mode is missing, choose an advertised one in Custom; a stale saved profile will be refused until edited. Native modes are preferred for generated presets. Existing 0.4 display roles and saved profiles remain usable, subject to current mode availability. Actual game render resolution is controlled by the game, not by Display Switcher. HDR/WCG are preserved and checked during changes; this release does not provide per-profile HDR toggles.

![Custom profile editor](docs/custom.png)

## Steam Big Picture

1. Add the executable AppImage as a non-Steam game.
2. Disable forced Proton compatibility for this native Linux program.
3. Use `--fullscreen` in Launch Options. The app is designed for keyboard arrows or D-pad/left stick, Enter/A, Escape/B.
4. After confirming a successful profile change in fullscreen, the app exits back to Steam.

For direct shortcuts, use `--fullscreen --profile tv-performance`, `--fullscreen --profile tv-only`, `--fullscreen --profile tv-cinema`, `--fullscreen --profile pc-only` or any of the built-in keys above. Named profiles: `--fullscreen --profile saved:<id>`, replacing the ID with the actual one on My Profiles. The old `--profile custom` key applies the last confirmed custom profile if one exists for the selected pair. `--tv-scale 150` optionally overrides TV scale; `--pc-scale 100` overrides PC scale. Remove the old `--force` argument from any Steam shortcuts. Complete Display Setup before launching direct shortcuts.

SDL2 controllers are supported through the host SDL2 library. Steam Input can alternatively map the controller to arrow keys, Enter and Escape. Physical controller behavior and Steam's own fullscreen screen placement must be checked on the actual device.

## Diagnostics

Open **Diagnostics** in the main menu to see the current display capabilities, recent switch requests and outcomes, basic system/session information and errors. The last 40 events are stored locally in `diagnostics-v05.json`. Copy the report or save it as a text file; no telemetry or automatic upload is performed. Display UUIDs and common personal paths are redacted; review the text before sharing. The older `--status` command may contain raw display IDs and is intended for local troubleshooting.

![Diagnostics preview in demo mode](docs/diagnostics.png)

## Troubleshooting

```bash
./DisplaySwitcher-0.5-x86_64.AppImage --diagnostics
./DisplaySwitcher-0.5-x86_64.AppImage --status
./DisplaySwitcher-0.5-x86_64.AppImage --list-profiles
./DisplaySwitcher-0.5-x86_64.AppImage --dry-run --profile quality
./DisplaySwitcher-0.5-x86_64.AppImage --demo --windowed
./DisplaySwitcher-0.5-x86_64.AppImage --demo --dry-run --profile tv-performance
```

You can explicitly set both roles with `--pc-output DP-1 --tv-output HDMI-A-2` (example only). The demo uses synthetic monitor identities and never writes real configuration or runs real display commands. The actual program needs KDE's `kscreen-doctor`, system `/usr/bin/python3` for the detached rollback process, and SDL2 for direct gamepad input. The Python/Qt GUI is bundled. On CachyOS these dependencies normally come from kscreen, python and sdl2-compat or sdl2. If FUSE is unavailable, try `APPIMAGE_EXTRACT_AND_RUN=1` before the executable.

Configuration is stored under `$XDG_CONFIG_HOME/display-switcher` (usually ~/.config/display-switcher). v0.5 continues using the v0.4 pair and named profile files and leaves v0.3 files intact, except for shared scale preferences on compatible 1440p/4K setups. The earlier saved Custom mode can be loaded on compatible hardware. No data or diagnostics are sent over the network.

Profile changes are preflight-checked, submitted in a single KDE configuration operation, then checked by reading back actual output state, mode, scale, clone direction and HDR/WCG. A separate worker attempts rollback after 15 seconds if not confirmed. Physical disconnects, an unsupported KDE API, driver problems, or a worker crash may prevent recovery, so first test in a normal desktop session with both screens connected. The program supports the KDE mirror commands used by the existing v0.3 setup; compatibility with other versions/drivers is not guaranteed.

## Source and build

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install PySide6-Essentials==6.8.3
python main.py --demo
python -m unittest -v
python main.py --windowed
```

To run the source version from Steam, add the virtual environment's absolute `/.venv/bin/python` path (inside your extracted source directory) as a non-Steam game and use the absolute path to `main.py` in quotes followed by `--fullscreen` as its launch options. Do not force Proton.

The build helper is `./build-appimage.sh /path/to/portable-python /path/to/appimagetool /path/to/runtime-x86_64`. It uses a portable Python 3.12 runtime, PySide6 Essentials, and an AppImage Type 2 runtime. The application's matching source and GPLv3 license are included. Before a public binary release, verify third-party redistribution obligations and publish complete corresponding source/build information. Wider hardware testing is recommended.

48 automated tests cover mode selection, output switching, rollback, identity validation, profile validation, alternative display capabilities, refusal of missing/custom generated modes and diagnostics privacy. GUI paths have been exercised offscreen with simulated outputs. Versions 0.3 and 0.4 were reported working on the original user's real setup. Version 0.5 has also been reported working on the author's physical display setup; broader hardware and physical controller compatibility remain unverified.

## License

Display Switcher application code is licensed under **GNU General Public License, version 3 only** (SPDX: GPL-3.0-only). See [LICENSE](LICENSE). Third-party components retain their own licenses.

## Third-party licenses
- Qt/PySide6 Essentials 6.8.3 / Shiboken6: LGPL-3.0/GPL, see the bundled LGPL/GPL license texts. Source: https://download.qt.io/archive/qt/6.8/6.8.3/single/ and https://code.qt.io/cgit/pyside/pyside-setup.git/ (tag v6.8.3). Licensing: https://doc.qt.io/qtforpython-6/faq/why.html#licensing.
- Python 3.12.16: Python Software Foundation License, see licenses/Python-LICENSE.txt. Source: https://github.com/python/cpython/tree/v3.12.16.
- AppImage Type 2 Runtime: MIT, https://github.com/AppImage/type2-runtime. Distributed as the original runtime.
- The libraries are dynamically linked. Extract the AppImage with `--appimage-extract`, replace compatible Qt/PySide6 libraries and run `squashfs-root/AppRun` directly. Nothing in the application prevents modification or debugging of these libraries.

KDE command implementation reference: https://github.com/KDE/libkscreen/blob/master/src/doctor/doctor.cpp

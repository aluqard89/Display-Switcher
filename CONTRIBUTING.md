# Contributing

Target environment: KDE Plasma Wayland, with two selected connected display outputs.

Run the simulation before testing physical displays:
```bash
python main.py --demo
python -m unittest -v
```

All automated tests must be safe to run without physical display changes. For real tests, start in windowed mode and keep both displays connected until the confirmation and rollback flow is verified. Do not use root.

Changes should preserve the independent rollback worker, avoid unadvertised timing generation, avoid audio-routing changes, and remain usable with a controller. Bug reports should include a reviewed diagnostic report.

Contributions to the application are under GPL-3.0-only. Third-party dependencies retain their respective licenses.

# rm_serial_monitor

Standalone RoboMaster serial UDP telemetry monitor, raw `.bin` recorder, and offline decoder.

## Quick Start

Real-machine telemetry consists of two commands:

1. **Jetson / Linux (sender)** — launch the vision executable and forward raw binary serial frames over UDP:

   ```bash
   ./scripts/start_linux.sh \
       --project /path/to/visual_inspection_B \
       --config configs/balance1.yaml \
       --binary standard_mpc \
       --target 192.168.1.100 \
       --port 9871
   ```

   Alternatively, copy `configs/connection.example.yaml` to `configs/connection.yaml` (gitignored) and omit repeated CLI flags.

2. **Windows (receiver & plotter)** — install once, then launch the desktop waveform GUI:

   ```powershell
   py -3.11 -m pip install -e ".[gui]"
   py -3.11 -m serial_monitor --port 9871
   ```

   Or double-click `scripts\start_gui.bat`.

> **Python version note (Windows):** `PyQt5` and `PyQtWebEngine` prebuilt wheels are available on **Python 3.11** (not Python 3.13). If your default `py -3` points to 3.13, use `py -3.11` for the GUI, or install core-only with `py -3 -m pip install -e .` and pass `--server` for headless/browser mode.

## Common Modes

| Task | Command |
|---|---|
| Windows GUI (live UDP) | `py -3.11 -m serial_monitor --port 9871` or `scripts\start_gui.bat` |
| Windows GUI (demo data, no hardware) | `py -3.11 -m serial_monitor --demo` |
| Headless HTTP server (demo) | `py -3 -m serial_monitor --server --demo` |
| Classic PyQtGraph scope | `py -3.11 -m serial_monitor --classic --port 9871` |
| Jetson/Linux bridge | `./scripts/start_linux.sh --project <path> --target <windows-ip> --port 9871` |
| Offline `.bin` decode GUI | `py -3.11 -m serial_monitor offline` |
| Offline `.bin` decode CLI | `py -3.11 -m serial_monitor decode <file.bin> -o out/ --plot` |

## Project Layout

```text
rm_serial_monitor/
├── src/serial_monitor/
│   ├── __main__.py          # Unified CLI entry point
│   ├── application.py       # Application lifecycle & mode coordinator
│   ├── core/                # SP protocol, CRC16, in-memory Store
│   ├── communication/       # UDP receiver & live stream handling
│   ├── storage/             # RMSE .bin recorder/replay & offline decoder
│   ├── analysis/            # Tracking error, step response, latency estimation
│   ├── server/              # Embedded HTTP/SSE backend serving web/ assets
│   ├── gui/                 # QtWebEngine window, PyQtGraph scope, offline dialog
│   ├── web/                 # Packaged frontend HTML/CSS/JS assets
│   └── integration/         # Linux/Jetson vision launcher (aim_bridge)
├── configs/                 # connection.example.yaml template
├── scripts/                 # install.bat, start_gui.bat, start_linux.sh
├── docs/                    # Architecture, protocol, installation, usage docs
├── assets/                  # Static assets
├── records/                 # Local recordings (ignored by Git)
└── logs/                    # Local logs (ignored by Git)
```

> Note: Local test suites (`tests/`) and `scripts/run_tests.bat` are kept in the local workspace and listed in `.gitignore` so GitHub stays free of debug/test files.

## Documentation

- [Architecture](docs/architecture.md)
- [Protocol](docs/protocol.md)
- [Installation](docs/installation.md)
- [Usage](docs/usage.md)

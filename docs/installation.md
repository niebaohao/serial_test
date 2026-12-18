# Installation

## Windows (Receiver / GUI)

Recommended: **Python 3.11 (64-bit)** (prebuilt `PyQt5` and `PyQtWebEngine` wheels).

```powershell
cd D:\simulation\rm_serial_monitor
py -3.11 -m pip install -e ".[gui]"
```

Optional plotting support for `decode --plot`:

```powershell
py -3.11 -m pip install -e ".[gui,plot,config]"
```

Or run `scripts\install.bat` (automatically prefers `py -3.11` when installed).

### Core-only (No Qt / Python 3.12+)

If you only need the headless backend (`--server`), protocol decoding, or unit tests:

```powershell
py -3 -m pip install -e .
```

## Jetson / Linux (Sender / Bridge)

No GUI packages are required on Jetson. From the repository root:

```bash
chmod +x scripts/start_linux.sh
# Optional: editable install
python3 -m pip install --no-build-isolation --no-deps -e .
```

If you want to run the desktop GUI on Linux/Jetson:

```bash
sudo apt install python3-pyqt5 python3-pyqt5.qtwebengine python3-pyqtgraph python3-numpy
```

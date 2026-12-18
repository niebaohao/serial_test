# Usage

## 1. Configure Connection (Optional)

Copy `configs/connection.example.yaml` to `configs/connection.yaml` and fill in your local Jetson vision project path and Windows IPv4 address. `configs/connection.yaml` is ignored by Git.

Environment variables are also supported by `aim_bridge`:

- `RM_VISION_PROJECT`: Path to the Linux vision repository root (e.g. `visual_inspection_B`).
- `RM_SERIAL_TARGET`: Windows receiver IPv4 address.
- `RM_SERIAL_PORT`: UDP port (default `9871`).

## 2. Live Telemetry (Jetson -> Windows)

On Windows:

```powershell
py -3.11 -m serial_monitor --port 9871
# or double-click scripts\start_gui.bat
```

On Jetson / Linux:

```bash
./scripts/start_linux.sh \
    --project /path/to/visual_inspection_B \
    --config configs/balance1.yaml \
    --binary standard_mpc \
    --target 192.168.1.100 \
    --port 9871
```

## 3. Demo Mode (No Hardware)

Desktop GUI:

```powershell
py -3.11 -m serial_monitor --demo
```

Headless HTTP server (open printed `http://127.0.0.1:8765` in a browser):

```powershell
py -3 -m serial_monitor --server --demo
```

## 4. Offline Decode & Replay

- Launch offline decode GUI: `py -3.11 -m serial_monitor offline`
- Decode from CLI: `py -3.11 -m serial_monitor decode path/to/file.bin -o out/ --plot`
- Self-test decoder: `py -3.11 -m serial_monitor decode --selftest`
- Replay in headless server: `py -3 -m serial_monitor --server --replay path/to/file.bin`

## 5. Hardware Items Requiring Physical Verification

- Jetson/Linux `aim_bridge` launching `standard_mpc` / `standard_debug_mpc` against a real `/dev/ttyACM*` port.
- Live LAN UDP streaming from Jetson to Windows and FPS forwarding.

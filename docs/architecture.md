# Architecture

`rm_serial_monitor` uses a standard Python `src/` package layout (`serial_monitor`) with five logical layers:

```text
+-----------------------------------+
|         Presentation              |  gui/, web/
+-----------------------------------+
|         Application               |  application.py, server/
+-----------------------------------+
|         Core Domain               |  core/, analysis/
+-----------------------------------+
|         Infrastructure            |  communication/, storage/
+-----------------------------------+
|         External Integration      |  integration/
+-----------------------------------+
```

## Module Responsibilities

- **`core/protocol.py`**: SP binary frame unpacking (`TX` 30 B, `RX` 44 B), CRC-16/X-25 (`0x8408`) verification, and `StreamDecoder`.
- **`core/store.py`**: Thread-safe ring-buffered frame and raw-packet `Store`, snapshot generation, CSV export, and `demo_loop`.
- **`communication/udp_source.py` & `live_udp.py`**: Non-blocking/threaded UDP receivers for `SVL1` frame batches and `SVF1` vision FPS datagrams.
- **`storage/recording.py` & `decoder.py`**: RMSE `.bin` raw recorder, timed offline replay, and batch decoder generating CSV, JSON report, summary text, and plots.
- **`analysis/analysis.py` & `latency.py`**: Aligned TX/RX tracking error, step-response metrics, and estimated follow delay.
- **`application.py`**: Coordinates active mode (`idle`, `demo`, `live_udp`, `replay`), recorder attachment, offline decode subprocess, and `Store` access.
- **`server/http_server.py`**: Embedded `ThreadingHTTPServer` providing JSON/SSE telemetry endpoints and serving packaged `web/` assets via `importlib.resources`.
- **`gui/`**:
  - `windows_gui.py`: Primary desktop launcher (QtWebEngine, or `--classic` PyQtGraph).
  - `desktop_window.py`: Hosts the embedded web GUI inside QtWebEngine with native file dialogs.
  - `native_scope.py`: Zero-JSON PyQtGraph dual-plot scope.
  - `offline_decode.py`: Qt dialog wrapper for offline `.bin` decoding.
- **`integration/aim_bridge.py`**: Linux/Jetson launcher that starts the compiled vision binary with `SP_SERIAL_UDP` and forwards vision FPS datagrams.

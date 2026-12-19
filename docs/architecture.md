## 模块职责

- **`core/protocol.py`**：解析 SP 二进制帧（`TX` 30 字节，`RX` 44 字节），校验 CRC-16/X-25（`0x8408`），并提供 `StreamDecoder`。
- **`core/store.py`**：线程安全的帧及原始数据包环形缓冲区 `Store`，负责快照生成、CSV 导出和 `demo_loop`。
- **`communication/udp_source.py`、`live_udp.py` 和 `ekf_source.py`**：UDP 接收器，分别用于接收 `SVL1`/`SVF1` 串口遥测数据报，以及独立端口（默认 `9870`）的 EKF JSON 诊断流与 3 线稳定度分析。
- **`storage/recording.py` 和 `decoder.py`**：RMSE `.bin` 原始录制、定时离线回放，以及批量解码并生成 CSV、JSON 报告、摘要文本和图表。
- **`analysis/analysis.py` 和 `latency.py`**：对齐 TX/RX 跟踪误差、阶跃响应指标和估算跟随延迟。
- **`application.py`**：协调运行模式（`idle`、`demo`、`live_udp`、`replay`）、录制器挂载、离线解码子进程和 `Store` 访问。
- **`server/http_server.py`**：内嵌 `ThreadingHTTPServer`，提供 JSON/SSE 遥测端点，并通过 `importlib.resources` 提供打包后的 `web/` 静态资源。
- **`gui/`**：
  - `windows_gui.py`：主要桌面启动入口（可使用 QtWebEngine，或通过 `--classic` 使用 PyQtGraph）。
  - `desktop_window.py`：在 QtWebEngine 中托管内嵌 Web 图形界面，并提供原生文件对话框。
  - `native_scope.py`：无 JSON 的 PyQtGraph 双曲线示波器。
  - `offline_decode.py`：用于离线解码 `.bin` 文件的 Qt 对话框封装。
- **`integration/aim_bridge.py`**：Linux/Jetson 启动器，通过 `SP_SERIAL_UDP` 与 `SP_PLOTTER_UDP` 启动已编译的视觉二进制文件，并转发视觉 FPS 数据报。

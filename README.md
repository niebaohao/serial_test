# rm_serial_monitor

独立的 RoboMaster 串口 UDP 遥测监控器、原始 `.bin` 录制工具和离线解码器。

## 快速开始

./scripts/start_linux.sh 本身就是用来启动自瞄程序的。直接用它代替平时启动 standard_mpc 的命令就行

实机遥测分为两条命令：

1. **Jetson / Linux（发送端）** — 启动视觉可执行文件，并通过 UDP 转发原始二进制串口帧：

   ```bash
   ./scripts/start_linux.sh \
       --project /path/to/visual_inspection_B \
       --config configs/balance1.yaml \
       --binary standard_mpc \
       --target 192.168.1.100 \
       --port 9871
   ```

   或者，将 `configs/connection.example.yaml` 复制为 `configs/connection.yaml`（该文件已被 Git 忽略），然后省略重复的命令行参数。

2. **Windows（接收端与绘图端）** — 安装一次，然后启动桌面波形界面：

   ```powershell
   py -3.11 -m pip install -e ".[gui]"
   py -3.11 -m serial_monitor --port 9871
   ```

   或双击 `scripts\start_gui.bat`。

> **Windows Python 版本说明：** `PyQt5` 和 `PyQtWebEngine` 的预编译 wheel 可用于 **Python 3.11**（不能用于 Python 3.13）。如果默认的 `py -3` 指向 3.13，请使用 `py -3.11` 启动 GUI；也可以仅安装核心版本：`py -3 -m pip install -e .`，并通过 `--server` 使用无图形界面/浏览器模式。

## 常用模式

| 任务 | 命令 |
|---|---|
| Windows GUI（实时 UDP + EKF 诊断） | `py -3.11 -m serial_monitor --port 9871 --ekf-port 9870` 或 `scripts\start_gui.bat` |
| Windows GUI（演示数据，无需硬件） | `py -3.11 -m serial_monitor --demo` |
| 无图形界面 HTTP 服务器（演示） | `py -3 -m serial_monitor --server --demo` |
| 经典 PyQtGraph 示波器 | `py -3.11 -m serial_monitor --classic --port 9871` |
| Jetson/Linux 桥接 | `./scripts/start_linux.sh --project <path> --target <windows-ip> --port 9871` |
| 离线 `.bin` 解码 GUI | `py -3.11 -m serial_monitor offline` |
| 离线 `.bin` 解码 CLI | `py -3.11 -m serial_monitor decode <file.bin> -o out/ --plot` |

## 项目结构

```text
rm_serial_monitor/
├── src/serial_monitor/
│   ├── __main__.py          # 统一 CLI 入口
│   ├── application.py       # 应用生命周期与模式协调器
│   ├── core/                # SP 协议、CRC16 校验、内存数据存储
│   ├── communication/       # UDP 接收器、实时流处理与 EKF 诊断接收（ekf_source）
│   ├── storage/             # RMSE .bin 录制/回放与离线解码器
│   ├── analysis/            # 跟踪误差、阶跃响应、延迟估计
│   ├── server/              # 提供 web/ 静态资源的嵌入式 HTTP/SSE 后端
│   ├── gui/                 # QtWebEngine 窗口、PyQtGraph 示波器、离线对话框
│   ├── web/                 # 打包的前端 HTML/CSS/JS 资源
│   └── integration/         # Linux/Jetson 视觉启动器（aim_bridge）
├── configs/                 # connection.example.yaml 模板
├── scripts/                 # install.bat、start_gui.bat、start_linux.sh
├── docs/                    # 架构、协议、安装与使用文档
├── assets/                  # 静态资源
├── records/                 # 本地录制文件（已由 Git 忽略）
└── logs/                    # 本地日志（已由 Git 忽略）
```

> 提示：本地可通过 `scripts\run_tests.bat` 或 `py -3.11 -m unittest discover -s tests` 运行 `tests/` 下的自动化测试；录制数据（`records/`）、日志（`logs/`）和本机配置（`configs/connection.yaml`）均已列入 `.gitignore`。

## 文档

- [架构](docs/architecture.md)
- [协议](docs/protocol.md)
- [安装](docs/installation.md)
- [使用](docs/usage.md)

# 使用说明

## 1. 配置连接（可选）

将 `configs/connection.example.yaml` 复制为 `configs/connection.yaml`，然后填写本地 Jetson 视觉项目路径和 Windows IPv4 地址。`configs/connection.yaml` 已被 Git 忽略，不会提交。

`aim_bridge` 同时支持以下环境变量：

- `RM_VISION_PROJECT`：Linux 视觉仓库根目录的路径（例如 `visual_inspection_B`）。
- `RM_SERIAL_TARGET`：Windows 接收端的 IPv4 地址。
- `RM_SERIAL_PORT`：UDP 端口（默认 `9871`）。

## 2. 实时遥测（Jetson -> Windows）

在 Windows 上运行：

```powershell
py -3.11 -m serial_monitor --port 9871
# 或双击 scripts\start_gui.bat
```

在 Jetson / Linux 上运行：

```bash
./scripts/start_linux.sh \
    --project /path/to/visual_inspection_B \
    --config configs/balance1.yaml \
    --binary standard_mpc \
    --target 192.168.1.100 \
    --port 9871
```

## 3. 演示模式（无需硬件）

桌面图形界面：

```powershell
py -3.11 -m serial_monitor --demo
```

无图形界面的 HTTP 服务器（在浏览器中打开终端输出的 `http://127.0.0.1:8765`）：

```powershell
py -3 -m serial_monitor --server --demo
```

## 4. 离线解码与回放

- 启动离线解码图形界面：`py -3.11 -m serial_monitor offline`
- 使用命令行解码：`py -3.11 -m serial_monitor decode path/to/file.bin -o out/ --plot`
- 自检解码器：`py -3.11 -m serial_monitor decode --selftest`
- 在无图形界面服务器中回放：`py -3 -m serial_monitor --server --replay path/to/file.bin`

## 5. 需要现场验证的硬件项目

- Jetson/Linux 上的 `aim_bridge` 是否能通过真实的 `/dev/ttyACM*` 串口启动 `standard_mpc` 或 `standard_debug_mpc`。
- Jetson 到 Windows 的局域网 UDP 实时数据流，以及 FPS 转发功能。

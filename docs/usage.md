# 使用说明

## 1. 配置连接（可选）

将 `configs/connection.example.yaml` 复制为 `configs/connection.yaml`，然后填写本地 Jetson 视觉项目路径和 Windows IPv4 地址。`configs/connection.yaml` 已被 Git 忽略，不会提交。

`aim_bridge` 同时支持以下环境变量：

- `RM_VISION_PROJECT`：Linux 视觉仓库根目录的路径（例如 `visual_inspection_B`）。
- `RM_SERIAL_TARGET`：Windows 接收端的 IPv4 地址。
- `RM_SERIAL_PORT`：串口遥测 UDP 端口（默认 `9871`）。
- `RM_EKF_PORT`：EKF JSON 诊断 UDP 端口（默认 `9870`，设为 `0` 关闭）。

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

## 5. EKF 稳定度诊断（3 条线）

在主界面控制栏点击 **「EKF 诊断」** 按钮即可展开面板（默认监听 `9870/UDP`，也可用 `--ekf-port 0` 关闭；`--demo` 模式下自带模拟 EKF 波形）：

1. **转速 $\omega$ 与切板跃迁**：观察匀速段波动标准差，以及红色切板竖线处的尖峰幅值（尖峰过大说明换板逻辑或观测噪声 $R$ 未处理好）。
2. **预测位置 vs 观测/真实位置**：支持切换 `Yaw / X / Y / Z`，自动给出跟踪 RMSE、估计滞后（$Q$ 偏小易滞后）与高频抖动（$Q$ 偏大或 $R$ 偏小易抖动）。
3. **跟踪残差与变速收敛**：观察变速后的收敛时间与超调百分比，判断是否出现过冲震荡。

> 实机联调时，`scripts/start_linux.sh` 会自动向视觉进程注入 `SP_PLOTTER_UDP=<Windows IP>:9870`；Windows 防火墙需同时放行 `9871/UDP` 和 `9870/UDP`。

## 6. 需要现场验证的硬件项目

- Jetson/Linux 上的 `aim_bridge` 是否能通过真实的 `/dev/ttyACM*` 串口启动 `standard_mpc` 或 `standard_debug_mpc`。
- Jetson 到 Windows 的局域网 UDP 实时数据流（`9871/UDP` 串口帧、`9870/UDP` EKF JSON）以及 FPS 转发功能。

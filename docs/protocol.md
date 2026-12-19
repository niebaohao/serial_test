# 通信协议

`rm_serial_monitor` 完整兼容视觉仓库中 `io/gimbal/gimbal.hpp` 所定义的 SP 协议，以及 `io/gimbal/serial_recorder.cpp` 写入的 RMSE 二进制日志格式；上述文件仍保留在视觉仓库中。

## 串口帧（紧凑结构、小端序、弧度制）

- **帧头**：2 字节 `b"SP"`
- **校验**：末尾为 2 字节小端序 CRC-16（初始值 `0xFFFF`，反射多项式 `0x8408`）。

### VisionToGimbal（`TX`，30 字节）

结构格式：`<2sB6fBH`

1. `head`（`2s`）：`SP`
2. `mode`（`B`）：`0..2`
3. `yaw`、`yaw_vel`、`yaw_acc`（`3f`）：弧度制
4. `pitch`、`pitch_vel`、`pitch_acc`（`3f`）：弧度制
5. `target_id`（`B`）
6. `crc16`（`H`）

### GimbalToVision（`RX`，44 字节）

结构格式：`<2sB9fHBH`

1. `head`（`2s`）：`SP`
2. `mode`（`B`）：`0..3`
3. `qw`、`qx`、`qy`、`qz`（`4f`）：四元数（解码时派生欧拉角 `q_yaw`、`q_pitch`、`q_roll` 及 `q_norm`）
4. `yaw`、`yaw_vel`、`pitch`、`pitch_vel`（`4f`）：弧度制
5. `bullet_speed`（`f`）
6. `bullet_count`（`H`）
7. `enemy_color`（`B`）
8. `crc16`（`H`）

## UDP 传输

- **`SVL1`**（默认 `9871/UDP`）：视觉进程通过 `SP_SERIAL_UDP=<ip>:<port>` 流式发送的原始 RMSE 记录载荷。
- **`SVF1`**（复用 `9871/UDP`）：由 `aim_bridge` 转发的轻量级视觉 FPS 数据报。
- **EKF JSON 诊断流**（默认 `9870/UDP`，可选）：与视觉工程 `tools::Plotter` 兼容（通过 `SP_PLOTTER_UDP=<ip>:<port>` 指定接收端），用于传输敌车 EKF 内部状态，不占用物理串口带宽：
  - `t`：发送端时间（秒）
  - `w`（可选 `true_w`）：敌车估计转速 $\omega$（rad/s）及仿真真值
  - `jumped` / `armor_id`：切板跃迁标记与当前匹配装甲板 ID
  - `pred_x`、`pred_y`、`pred_z`、`pred_yaw`：EKF 预测位姿
  - `meas_x`、`meas_y`、`meas_z`、`meas_yaw`（可选 `true_*`）：视觉观测或仿真真实位姿

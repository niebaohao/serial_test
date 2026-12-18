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

- **`SVL1`**：视觉进程通过 `SP_SERIAL_UDP=<ip>:<port>` 流式发送的原始 RMSE 记录载荷。
- **`SVF1`**：由 `aim_bridge` 转发的轻量级视觉 FPS 数据报。

# Protocol

`rm_serial_monitor` preserves full wire compatibility with the SP protocol defined in `io/gimbal/gimbal.hpp` and the RMSE binary log format written by `io/gimbal/serial_recorder.cpp` (both remain in the vision repository).

## Serial Frames (Packed, Little Endian, Radians)

- **Header**: 2 bytes `b"SP"`
- **Checksum**: Trailing 2-byte little-endian CRC-16 (init `0xFFFF`, reflected polynomial `0x8408`).

### VisionToGimbal (`TX`, 30 bytes)

Struct format: `<2sB6fBH`

1. `head` (`2s`): `SP`
2. `mode` (`B`): `0..2`
3. `yaw`, `yaw_vel`, `yaw_acc` (`3f`): radians
4. `pitch`, `pitch_vel`, `pitch_acc` (`3f`): radians
5. `target_id` (`B`)
6. `crc16` (`H`)

### GimbalToVision (`RX`, 44 bytes)

Struct format: `<2sB9fHBH`

1. `head` (`2s`): `SP`
2. `mode` (`B`): `0..3`
3. `qw`, `qx`, `qy`, `qz` (`4f`): quaternion (Euler angles `q_yaw`, `q_pitch`, `q_roll` and `q_norm` are derived on decode)
4. `yaw`, `yaw_vel`, `pitch`, `pitch_vel` (`4f`): radians
5. `bullet_speed` (`f`)
6. `bullet_count` (`H`)
7. `enemy_color` (`B`)
8. `crc16` (`H`)

## UDP Transport

- **`SVL1`**: Raw RMSE record payloads streamed from the vision process (`SP_SERIAL_UDP=<ip>:<port>`).
- **`SVF1`**: Lightweight vision FPS datagrams forwarded by `aim_bridge`.

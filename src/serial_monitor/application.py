"""Application lifecycle, mode dispatch, recording, replay, and analysis coordinator."""
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from .analysis.analysis import response_summary, step_response
from .analysis.latency import estimate_follow_delay
from .communication.ekf_source import EkfStore, EkfUdpSource, ekf_demo_loop
from .communication.udp_source import UdpSource
from .core.protocol import RX, TX
from .core.store import Store, demo_loop
from .storage.recording import Recorder, Replay


def _default_root():
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / 'pyproject.toml').is_file():
        return candidate
    return Path.cwd()


ROOT = _default_root()


class Application:
    def __init__(self, demo=False, udp=None, native=None, push_hz=60, capacity=60000, ekf_udp=None):
        try:
            push_hz = float(push_hz)
            if not math.isfinite(push_hz):
                raise ValueError
        except (TypeError, ValueError):
            push_hz = 60.
        self.push_hz = min(240., max(20., push_hz))
        try:
            capacity = int(capacity)
        except (TypeError, ValueError):
            capacity = 60000
        self.store = Store('演示数据' if demo else '等待 UDP 遥测', capacity=max(2, capacity))
        self.lock = threading.RLock()
        self.mode = 'demo' if demo else 'idle'
        self.recorder = self.replay = None
        self.udp = None
        self._last_udp = dict(udp) if isinstance(udp, dict) else None
        self.native = native
        self.last_decode = None
        self.upload_dir = None
        self.demo = demo
        self.demo_stop = threading.Event()
        self.latency_lock = threading.Lock()
        self.latency_cache = None
        self.latency_at = 0.
        self.latency_epoch = -1
        self.ekf_store = EkfStore('EKF 演示数据' if demo else '等待 EKF UDP (9870)')
        self.ekf_udp = None
        if demo:
            threading.Thread(target=demo_loop, args=(self.store, self.demo_stop), daemon=True).start()
            threading.Thread(target=ekf_demo_loop, args=(self.ekf_store, self.demo_stop), daemon=True).start()
        if udp:
            self.start_udp(**udp)
        if ekf_udp:
            self.start_ekf_udp(**ekf_udp)

    def start_ekf_udp(self, host='0.0.0.0', port=9870, source_ip=None):
        with self.lock:
            if self.ekf_udp is not None:
                self.ekf_udp.close()
                self.ekf_udp = None
            self.ekf_udp = EkfUdpSource(self.ekf_store, host=host, port=int(port), source_ip=source_ip)
            return self.ekf_udp.snapshot()

    def ekf_snapshot(self, since=0, axis='yaw', window=10.0):
        data = self.ekf_store.snapshot(since, axis=axis, window=window)
        data['udp'] = self.ekf_udp.snapshot() if self.ekf_udp is not None else None
        data['demo'] = self.demo
        return data

    def clear_ekf(self):
        self.ekf_store.clear()
        return {'ok': True}

    def record_raw(self, direction, packet, timestamp, crc_ok, **metadata):
        self.store.add_packet(direction, packet, timestamp, crc_ok, **metadata)
        recorder = self.recorder
        if recorder:
            recorder.add(direction, packet, timestamp, crc_ok)

    def start_replay(self, path, upload_dir=None, name=None):
        with self.lock:
            if self.demo or self.mode == 'live_udp':
                raise ValueError('请先停止 UDP 实时接收；演示模式请重新启动后加载文件')
            candidate = Replay(path, self.store.add, self.store.reject, 0, self.record_raw)
            self.stop()
            self.store.reset('离线回放 · ' + (name or Path(path).name))
            candidate.base_time = self.store.start
            self.replay, self.upload_dir = candidate, upload_dir
            self.mode = 'replay'
            candidate.control('play')
            return candidate.snapshot()

    def start_udp(self, host='0.0.0.0', port=9871, source_ip=None):
        """Low-latency live source: decode SVL1 datagrams straight into the store."""
        with self.lock:
            if self.demo or self.mode == 'replay':
                raise ValueError('请先退出演示或停止回放，再启动 UDP 实时接收')
            port = int(port)
            self._last_udp = dict(host=host, port=port, source_ip=source_ip)
            self.stop()
            self.recorder = None
            self.store.reset(f'UDP 实时 · {host}:{port}')
            self.mode = 'live_udp'
            try:
                self.udp = UdpSource(self.store, host=host, port=port, source_ip=source_ip)
            except Exception:
                self.mode = 'idle'
                raise
            return self.udp.snapshot()

    def resume_udp(self):
        with self.lock:
            if not self._last_udp:
                raise ValueError('没有可恢复的 UDP 监听配置')
            return self.start_udp(**self._last_udp)

    def replay_control(self, action, speed=None):
        with self.lock:
            if not self.replay:
                raise ValueError('尚未加载日志')
            if action == 'restart':
                with self.replay.condition:
                    self.replay.control('pause')
                    self.store.reset(self.store.source)
                    self.replay.base_time = self.store.start
                    self.replay.control('restart')
            else:
                self.replay.control(action, speed)
            return self.replay.snapshot()

    def stop(self):
        with self.lock:
            recorder = self.recorder
            if self.udp:
                self.udp.set_recorder(None)
                self.udp.close()
                self.udp = None
            self.recorder = None
            if recorder:
                recorder.close()
            if self.replay:
                self.replay.close()
                self.replay = None
            if self.upload_dir:
                self.upload_dir.cleanup()
                self.upload_dir = None
            if not self.demo:
                self.mode = 'idle'

    def _timeline_now(self):
        if self.replay:
            return self.replay.snapshot()['position']
        if self.udp is not None:
            return self.udp.now()
        return time.monotonic() - self.store.start

    def snapshot(self, since, *, lite=False):
        with self.lock:
            replay = self.replay.snapshot() if self.replay else None
            data = self.store.snapshot(since, replay['position'] if replay else self._timeline_now(), lite=lite)
            if lite:
                data.update(demo=self.demo, mode=self.mode, replay=replay,
                            recording=self.recorder.snapshot() if self.recorder else None,
                            udp=self.udp.snapshot(include_detail=False) if self.udp else None,
                            can_resume_udp=bool(self._last_udp and self.mode != 'live_udp'),
                            push_hz=self.push_hz)
            else:
                data.update(demo=self.demo, mode=self.mode,
                            replay=replay, recording=self.recorder.snapshot() if self.recorder else None,
                            protocol=dict(tx_bytes=TX.size, rx_bytes=RX.size),
                            udp=self.udp.snapshot() if self.udp else None,
                            can_resume_udp=bool(self._last_udp and self.mode != 'live_udp'),
                            push_hz=self.push_hz)
            return data

    def stream_event(self, since, timeout=0.05, *, lite=False):
        timeout = max(0.0, min(1.0, float(timeout)))
        with self.store.updated:
            self.store.updated.wait(timeout)
        return self.snapshot(since, lite=lite)

    def _auto_path(self, prefix):
        stamp = time.strftime('%Y%m%d_%H%M%S')
        unique = time.time_ns() % 1000000
        return ROOT / 'records' / 'serial' / f'{prefix}_{stamp}_{unique:06d}.bin'

    def save_cache(self, path=None):
        if not self.udp:
            raise ValueError('当前模式没有 UDP 原始缓存可保存')
        target = (Path(path).expanduser() if path else self._auto_path('serial')).resolve()
        count = self.udp.save(target)
        return {'path': str(target), 'count': count}

    def start_recording(self, path=None):
        with self.lock:
            if self.recorder is not None and self.recorder.snapshot()['active']:
                raise ValueError('已经在录制')
            target = (Path(path).expanduser() if path else self._auto_path('serial_record')).resolve()
            recorder = Recorder(target)
            previous = self.recorder
            self.recorder = recorder
            if self.udp:
                self.udp.set_recorder(recorder)
            if previous is not None:
                previous.close()
            return recorder.snapshot()

    def stop_recording(self):
        with self.lock:
            recorder = self.recorder
            if recorder is None:
                return None
            if self.udp:
                self.udp.set_recorder(None)
            recorder.stop()
            recorder.close()
            return recorder.snapshot()

    def recording_snapshot(self):
        return self.recorder.snapshot() if self.recorder else None

    def run_offline_decode(self, path, plot=True, out_dir=None):
        if not isinstance(path, str) or not path.strip():
            raise ValueError('请提供 .bin 原始日志路径')
        source = Path(path).expanduser()
        if not source.is_file():
            raise ValueError(f'日志文件不存在：{source}')
        if source.suffix.lower() != '.bin':
            raise ValueError('离线解码只接受 .bin 原始记录文件')
        source = source.resolve()
        output = Path(out_dir).expanduser().resolve() if out_dir else source.with_suffix('')
        command = [sys.executable, '-B', '-u', '-m', 'serial_monitor.storage.decoder',
                   str(source), '--out-dir', str(output)]
        if plot:
            command.append('--plot')
        try:
            completed = subprocess.run(command, capture_output=True, text=True,
                                       encoding='utf-8', errors='replace', timeout=300, cwd=str(ROOT))
        except (OSError, subprocess.SubprocessError) as exc:
            result = dict(path=str(source), output_dir=str(output), plot=bool(plot),
                          returncode=-1, output='', error=str(exc))
            self.last_decode = result
            return result
        lines = [line for line in ((completed.stdout or '') + (completed.stderr or '')).splitlines() if line.strip()]
        result = dict(path=str(source), output_dir=str(output), plot=bool(plot),
                      returncode=completed.returncode,
                      output='\n'.join(lines[-20:]),
                      error='' if completed.returncode == 0 else ('\n'.join(lines[-12:]) or '离线解码失败'))
        self.last_decode = result
        return result

    def open_directory(self, path):
        if not isinstance(path, (str, os.PathLike)) or not str(path).strip():
            raise ValueError('请提供要打开的目录路径')
        target = Path(path).expanduser()
        if not target.exists():
            raise ValueError(f'路径不存在：{target}')
        target = target.resolve()
        try:
            if os.name == 'nt':
                os.startfile(str(target))
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', str(target)])
            else:
                subprocess.Popen(['xdg-open', str(target)])
        except OSError as exc:
            raise ValueError(f'无法打开目录：{exc}')
        return {'ok': True}

    def start_offline_replay(self, path, speed=None):
        if not isinstance(path, str) or not path.strip():
            raise ValueError('请提供 .bin 原始日志路径')
        source = Path(path).expanduser()
        if not source.is_file():
            raise ValueError(f'日志文件不存在：{source}')
        with self.lock:
            candidate = Replay(source, self.store.add, self.store.reject, 0, self.record_raw)
            self.stop()
            self.store.reset('离线回放 · ' + source.name)
            candidate.base_time = self.store.start
            self.replay = candidate
            self.mode = 'replay'
            if speed is not None:
                candidate.control('speed', float(speed))
            candidate.control('play')
            return candidate.snapshot()

    def native_status(self):
        return dict(available=self.native is not None,
                    recording=self.recording_snapshot(),
                    last_decode=self.last_decode,
                    mode=self.mode,
                    can_resume_udp=bool(self._last_udp and self.mode != 'live_udp'),
                    capabilities=['save', 'record', 'decode', 'open'] if self.native is not None else [])

    def handle_native(self, action, payload):
        payload = payload if isinstance(payload, dict) else {}
        if self.native is not None:
            return self.native.handle(action, payload)
        if action == 'save':
            return self.save_cache(payload.get('path'))
        if action == 'record-start':
            return self.start_recording(payload.get('path'))
        if action == 'record-stop':
            return self.stop_recording()
        if action == 'decode':
            return self.run_offline_decode(payload.get('path'), bool(payload.get('plot', True)),
                                           payload.get('out_dir'))
        if action == 'open':
            return self.open_directory(payload.get('path'))
        if action == 'replay':
            return self.start_offline_replay(payload.get('path'), payload.get('speed'))
        if action == 'udp-resume':
            return self.resume_udp()
        if action == 'status':
            return self.native_status()
        raise ValueError(f'未知的本地快捷操作：{action}')

    def latency_snapshot(self):
        clock = time.monotonic()
        with self.lock:
            mode = self.mode
            now = self._timeline_now()
        with self.latency_lock:
            with self.store.lock:
                epoch = self.store.epoch
                ages = {d: max(0., (clock - self.store.packet_observed[d]) * 1000)
                        if d in self.store.packet_observed else None for d in ('tx', 'rx')}
                if self.latency_cache is None or epoch != self.latency_epoch or clock - self.latency_at >= 1:
                    frames = [f for f in self.store.frames if now - 6.5 <= f['t'] <= now + .1]
                else:
                    frames = None
            if frames is not None:
                frames.sort(key=lambda f: f['t'])
                self.latency_cache = estimate_follow_delay(frames, now)
                self.latency_at, self.latency_epoch = clock, epoch
            baud = 921600
            return dict(mode=mode, following=self.latency_cache, observed_age_ms=ages,
                        wire_time_ms=dict(tx=TX.size * 10 * 1000 / baud, rx=RX.size * 10 * 1000 / baud),
                        baud=baud, note='跟随滞后为估计；当前协议无法测量准确串口 RTT')

    def analysis_snapshot(self, start=None, end=None):
        with self.lock:
            now = self._timeline_now()
        end = now if end is None else end
        start = max(0., end - 10) if start is None else start
        if not all(math.isfinite(t) for t in (start, end)) or start < 0 or end <= start or end - start > 120:
            raise ValueError('分析窗口必须是有效的 0–120 秒区间')
        frames = self.store.measurement_frames(end, end - start)
        result = response_summary(frames, start, end)
        result['step'] = {axis: step_response(frames, start, end, axis) for axis in ('yaw', 'pitch')}
        result.update(epoch=self.store.epoch, source=self.store.source,
                      oldest_available=min((f['t'] for f in frames), default=None))
        return result

    def close(self):
        self.demo_stop.set()
        self.stop()
        if self.ekf_udp is not None:
            self.ekf_udp.close()
            self.ekf_udp = None

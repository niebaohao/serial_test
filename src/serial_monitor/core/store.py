"""In-memory telemetry frame/packet store and synthetic demo generator."""
import csv
import io
import math
import threading
import time
from collections import deque

from .protocol import FIELDS, RX, TX, ProtocolError, crc16, decode_frame


class Store:
    def __init__(self, source, capacity=60000):
        self.source = source
        self.frames = deque(maxlen=capacity)
        self.lock = threading.RLock()
        self.updated = threading.Condition(self.lock)
        self.start = time.monotonic()
        self.seq = self.epoch = 0
        self.epoch_start_seq = 0
        self.rejected = 0
        self.errors = {}
        self.last_error = ''
        self.latest = {}
        self.rates = {'rx': deque(), 'tx': deque()}
        self.max_gap_ms = {'rx': 0.0, 'tx': 0.0}
        self.packets = deque(maxlen=1000)
        self.packet_seq = 0
        self.latest_packets = {}
        self.packet_observed = {}

    def add_packet(self, direction, packet, timestamp=None, crc_ok=None, *, status=None, log_seq=None, log_ns=None):
        stamp = time.monotonic() if timestamp is None else timestamp
        calculated = crc16(packet[:-2]) if len(packet) >= 2 else None
        received = int.from_bytes(packet[-2:], 'little') if len(packet) >= 2 else None
        valid_crc = calculated == received and calculated is not None
        values, error = None, ''
        try:
            decoded_direction, values = decode_frame(packet)
            if decoded_direction != direction:
                values, error = None, '日志方向与协议长度不符'
        except ProtocolError as exc:
            error = str(exc)
        with self.lock:
            self.packet_seq += 1
            item = dict(seq=self.packet_seq, t=max(0, stamp - self.start), direction=direction,
                        length=len(packet), hex=packet.hex(' ').upper(), crc_ok=valid_crc,
                        crc_received=received, crc_calculated=calculated, values=values,
                        error=error, log_status=status, log_seq=log_seq,
                        log_time_ns=str(log_ns) if log_ns is not None else None)
            self.packets.append(item)
            self.latest_packets[direction] = item
            self.packet_observed[direction] = time.monotonic()
            self.updated.notify_all()

    def packet_snapshot(self, direction='both', limit=30):
        with self.lock:
            items = [p for p in reversed(self.packets)
                     if direction == 'both' or p['direction'] == direction][:limit]
            return dict(packets=items, latest=dict(self.latest_packets),
                        retained=len(self.packets), capacity=self.packets.maxlen,
                        cursor=self.packet_seq, epoch=self.epoch)

    def add(self, direction, values, timestamp=None, *, exact_t=None, log_seq=None, log_ns=None):
        with self.lock:
            if exact_t is not None:
                # Keep sender-relative time bit-exact without float start+x-start drift.
                t = max(0.0, float(exact_t))
            else:
                stamp = time.monotonic() if timestamp is None else timestamp
                t = max(0, stamp - self.start)
            self.seq += 1
            previous = self.latest.get(direction)
            if previous:
                self.max_gap_ms[direction] = max(self.max_gap_ms[direction], (t - previous['t']) * 1000)
            frame = dict(seq=self.seq, t=t, direction=direction, values=values)
            if log_seq is not None or log_ns is not None:
                frame.update(log_seq=log_seq, log_time_ns=str(log_ns) if log_ns is not None else None)
            else:
                packet = self.latest_packets.get(direction)
                if packet and abs(packet['t'] - t) < 1e-9:
                    frame.update(log_seq=packet['log_seq'], log_time_ns=packet['log_time_ns'])
            self.frames.append(frame)
            self.latest[direction] = frame
            self.rates[direction].append(t)
            self._trim_rates(t)
            self.updated.notify_all()

    def add_record(self, direction, payload, *, timestamp=None, exact_t=None, crc_ok=True,
                   values=None, error='', status=None, log_seq=None, log_ns=None, notify=True):
        """Fast path: record raw packet metadata and decoded frame under one lock."""
        with self.lock:
            stamp = time.monotonic() if timestamp is None else timestamp
            packet_t = max(0, stamp - self.start)
            received = int.from_bytes(payload[-2:], 'little') if len(payload) >= 2 else None
            log_time_ns = None if log_ns is None else str(log_ns)
            self.packet_seq += 1
            item = {'seq': self.packet_seq, 't': packet_t, 'direction': direction,
                    'length': len(payload), 'hex': payload.hex(' ').upper(),
                    'crc_ok': crc_ok, 'crc_received': received,
                    'crc_calculated': received if crc_ok else None,
                    'values': values, 'error': error, 'log_status': status,
                    'log_seq': log_seq, 'log_time_ns': log_time_ns}
            self.packets.append(item)
            self.latest_packets[direction] = item
            self.packet_observed[direction] = time.monotonic()
            if values is not None:
                t = max(0.0, float(exact_t)) if exact_t is not None else packet_t
                self.seq += 1
                previous = self.latest.get(direction)
                if previous:
                    self.max_gap_ms[direction] = max(self.max_gap_ms[direction], (t - previous['t']) * 1000)
                frame = {'seq': self.seq, 't': t, 'direction': direction, 'values': values}
                if log_seq is not None or log_ns is not None:
                    frame['log_seq'] = log_seq
                    frame['log_time_ns'] = log_time_ns
                self.frames.append(frame)
                self.latest[direction] = frame
                self.rates[direction].append(t)
                self._trim_rates(t)
            if notify:
                self.updated.notify_all()

    def _trim_rates(self, now):
        for stamps in self.rates.values():
            while stamps and stamps[0] < now - 2:
                stamps.popleft()

    def reject(self, reason):
        with self.lock:
            self.rejected += 1
            code = getattr(reason, 'code', 'other')
            self.errors[code] = self.errors.get(code, 0) + 1
            self.last_error = str(reason)

    def snapshot(self, since, now=None, *, lite=False):
        with self.lock:
            now = time.monotonic() - self.start if now is None else now
            self._trim_rates(now)
            selected = []
            for frame in reversed(self.frames):
                if frame['seq'] <= since:
                    break
                selected.append(frame)
                if len(selected) == 5000:
                    break
            selected.reverse()
            selected.sort(key=lambda frame: (frame['t'], frame['seq']))
            dropped = max(0, min(f['seq'] for f in selected) - max(since, self.epoch_start_seq) - 1) if selected else 0
            tracking = None
            rx, tx = self.latest.get('rx'), self.latest.get('tx')
            if rx and tx and tx['values'].get('mode', 0) and (
                    0 <= now - rx['t'] <= .25 and 0 <= now - tx['t'] <= .25 and abs(rx['t'] - tx['t']) <= .05):
                tracking = dict(yaw=math.remainder(tx['values']['yaw'] - rx['values']['yaw'], 2 * math.pi),
                                pitch=tx['values']['pitch'] - rx['values']['pitch'],
                                sample_offset_ms=abs(rx['t'] - tx['t']) * 1000)
            if lite:
                frames_out = [
                    [f['seq'], f['t'], 0 if f['direction'] == 'tx' else 1,
                     f['values'].get('mode', 0), f['values'].get('yaw'), f['values'].get('pitch')]
                    for f in selected
                ]
                latest_out = {}
                for direction, frame in self.latest.items():
                    vals = frame['values']
                    compact = {'yaw': vals.get('yaw'), 'pitch': vals.get('pitch'), 'mode': vals.get('mode')}
                    if direction == 'tx':
                        compact['target_id'] = vals.get('target_id')
                    else:
                        for k in ('bullet_speed', 'bullet_count', 'enemy_color', 'q_yaw', 'q_pitch', 'q_roll'):
                            if k in vals:
                                compact[k] = vals[k]
                    latest_out[direction] = {'seq': frame['seq'], 't': frame['t'], 'values': compact}
                return dict(lite=True, frames=frames_out, cursor=self.seq, now=now, source=self.source,
                            epoch=self.epoch, rejected=self.rejected, latest=latest_out, tracking=tracking,
                            rate={k: len(v) / min(2, max(now, .1)) for k, v in self.rates.items()},
                            retained=len(self.frames), capacity=self.frames.maxlen, dropped=dropped)
            return dict(frames=selected, cursor=self.seq, now=now, source=self.source, epoch=self.epoch,
                        rejected=self.rejected, errors=dict(self.errors), last_error=self.last_error,
                        latest=dict(self.latest), max_gap_ms=dict(self.max_gap_ms), tracking=tracking,
                        rate={k: len(v) / min(2, max(now, .1)) for k, v in self.rates.items()},
                        retained=len(self.frames), capacity=self.frames.maxlen, dropped=dropped)

    def measurement_frames(self, now, window=10):
        with self.lock:
            return sorted((f for f in self.frames if now - window - .1 <= f['t'] <= now + .001),
                          key=lambda frame: (frame['t'], frame['seq']))

    def export(self):
        with self.lock:
            frames = list(self.frames)
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(('time_s', 'direction') + FIELDS + ('log_sequence', 'original_log_time_ns'))
        for frame in frames:
            writer.writerow((f"{frame['t']:.9f}", frame['direction']) +
                            tuple(frame['values'].get(k, '') for k in FIELDS) +
                            (frame.get('log_seq', ''), frame.get('log_time_ns', '')))
        return output.getvalue().encode('utf-8-sig')

    def reset(self, source, start=None):
        with self.lock:
            self.start = time.monotonic() if start is None else start
            self.epoch += 1
            self.epoch_start_seq = self.seq
            self.frames.clear()
            self.latest.clear()
            self.packets.clear()
            self.latest_packets.clear()
            self.packet_observed.clear()
            self.source = source
            self.rejected = 0
            self.errors.clear()
            self.last_error = ''
            self.max_gap_ms = {'rx': 0.0, 'tx': 0.0}
            for stamps in self.rates.values():
                stamps.clear()
            self.updated.notify_all()


def demo_loop(store, stop):
    started = time.monotonic()
    while not stop.is_set():
        t = time.monotonic() - started
        yaw, pitch = .48 * math.sin(t * .8), .18 * math.sin(t * .55)
        actual_yaw, actual_pitch = .47 * math.sin((t - .1) * .8), .175 * math.sin((t - .08) * .55)
        cy, sy = math.cos(actual_yaw / 2), math.sin(actual_yaw / 2)
        cp, sp = math.cos(actual_pitch / 2), math.sin(actual_pitch / 2)
        tx = TX.pack(b'SP', 1, yaw, .384 * math.cos(t * .8), -.3072 * math.sin(t * .8),
                     pitch, .099 * math.cos(t * .55), -.05445 * math.sin(t * .55), 3, 0)
        rx = RX.pack(b'SP', 1, cy * cp, -sy * sp, cy * sp, sy * cp, actual_yaw,
                     .376 * math.cos((t - .1) * .8), actual_pitch,
                     .09625 * math.cos((t - .08) * .55), 26, 0, 1, 0)
        for packet in (tx, rx):
            packet = packet[:-2] + crc16(packet[:-2]).to_bytes(2, 'little')
            direction, values = decode_frame(packet)
            store.add_packet(direction, packet)
            store.add(direction, values)
        stop.wait(.01)

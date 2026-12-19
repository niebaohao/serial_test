"""EKF telemetry UDP JSON receiver, ring store, and 3-curve stability diagnostics.

Listens on an independent UDP port (default 9870, compatible with C++ ``tools::Plotter``)
so EKF internal diagnostics (omega, plate-switch jumps, predicted vs observed/true
position, and speed-change settling/overshoot) can be inspected alongside serial TX/RX
waveforms without modifying the physical serial protocol.
"""
from collections import deque
import json
import math
import socket
import threading
import time


def _finite(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _pick(data, *keys):
    for key in keys:
        if key in data:
            val = _finite(data[key])
            if val is not None:
                return val
    return None


def _wrap_pi(angle):
    return math.remainder(angle, 2.0 * math.pi)


def _sample_std(values):
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(max(0.0, var))


def _estimate_lag_ms(times, pred, ref, *, wrap=False, max_lag_ms=200.0):
    """Estimate lag (ms) where pred(t + lag) best matches ref(t).

    Positive lag_ms means ``pred`` lags behind ``ref`` (Q too small).
    """
    n = len(times)
    if n < 12:
        return None
    dts = [times[i] - times[i - 1] for i in range(1, n) if 1e-4 < times[i] - times[i - 1] < 0.25]
    if not dts:
        return None
    dts.sort()
    dt = dts[len(dts) // 2]
    if dt <= 0:
        return None
    # Unwrap angular signals before correlation.
    if wrap:
        p_u = [pred[0]]
        r_u = [ref[0]]
        for i in range(1, n):
            p_u.append(p_u[-1] + _wrap_pi(pred[i] - pred[i - 1]))
            r_u.append(r_u[-1] + _wrap_pi(ref[i] - ref[i - 1]))
        pred, ref = p_u, r_u

    mean_p = sum(pred) / n
    mean_r = sum(ref) / n
    dp = [v - mean_p for v in pred]
    dr = [v - mean_r for v in ref]
    var_p = sum(v * v for v in dp)
    var_r = sum(v * v for v in dr)
    if var_p < 1e-9 or var_r < 1e-9:
        return None

    max_shift = min(n // 3, max(1, int(round((max_lag_ms * 1e-3) / dt))))
    best_shift = 0
    best_corr = -2.0
    for shift in range(-max_shift, max_shift + 1):
        # shift > 0 => compare pred[i + shift] with ref[i] (pred lags ref)
        if shift >= 0:
            a, b = dp[shift:], dr[:n - shift]
        else:
            a, b = dp[:n + shift], dr[-shift:]
        if len(a) < 8:
            continue
        num = sum(x * y for x, y in zip(a, b))
        den = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
        if den <= 1e-12:
            continue
        corr = num / den
        if corr > best_corr:
            best_corr = corr
            best_shift = shift
    if best_corr < 0.35:
        return None
    return best_shift * dt * 1000.0


def _compute_step_metrics(times, est, ref=None):
    """Detect the latest significant speed step and estimate settling time & overshoot."""
    n = len(times)
    if n < 15:
        return None, None
    source = ref if (ref is not None and len(ref) == n) else est
    # Find largest sustained step between 0.25s pre-window and 0.25s post-window.
    best_idx = None
    best_jump = 0.0
    best_pre = 0.0
    best_post = 0.0
    for i in range(5, n - 5):
        t0 = times[i]
        pre = [source[j] for j in range(i - 1, -1, -1) if t0 - times[j] <= 0.25]
        post = [source[j] for j in range(i, n) if times[j] - t0 <= 0.35]
        if len(pre) < 3 or len(post) < 3:
            continue
        pre_m = sum(pre) / len(pre)
        post_m = sum(post) / len(post)
        jump = post_m - pre_m
        if abs(jump) >= 0.8 and abs(jump) > abs(best_jump):
            best_jump = jump
            best_idx = i
            best_pre = pre_m
            best_post = post_m
    if best_idx is None:
        return None, None

    # Refine target steady value from tail after step.
    t_step = times[best_idx]
    tail = [est[j] for j in range(best_idx, n) if times[j] - t_step >= 0.35]
    target = (sum(tail) / len(tail)) if len(tail) >= 3 else best_post
    step_mag = target - best_pre
    if abs(step_mag) < 0.5:
        return None, None

    sign = 1.0 if step_mag > 0 else -1.0
    band = max(0.15, 0.10 * abs(step_mag))

    # Overshoot: peak excursion beyond target in the step direction.
    peak_over = 0.0
    for j in range(best_idx, n):
        if times[j] - t_step > 1.5:
            break
        over = (est[j] - target) * sign
        if over > peak_over:
            peak_over = over
    overshoot_pct = (peak_over / abs(step_mag)) * 100.0

    # Settling time: earliest time after which est stays within ±band.
    settle_ms = None
    for j in range(best_idx, n):
        if abs(est[j] - target) <= band:
            stayed = True
            for k in range(j, n):
                if times[k] - times[j] > 0.3:
                    break
                if abs(est[k] - target) > band:
                    stayed = False
                    break
            if stayed:
                settle_ms = max(0.0, (times[j] - t_step) * 1000.0)
                break
    return settle_ms, overshoot_pct


def analyze_ekf_window(samples, axis='yaw'):
    """Compute the 3-curve EKF stability metrics over a sequence of samples."""
    if not samples:
        return {
            'count': 0,
            'axis': axis,
            'omega_std': None,
            'jump_count': 0,
            'max_jump_spike': None,
            'pos_rmse': None,
            'lag_ms': None,
            'jitter': None,
            'settle_ms': None,
            'overshoot_pct': None,
        }

    # 1. Omega stability & plate-switch jump spikes
    jump_times = [s['t'] for s in samples if s.get('jumped')]
    steady_w = []
    for s in samples:
        w = s.get('w')
        if w is None:
            continue
        near_jump = any(abs(s['t'] - jt) <= 0.15 for jt in jump_times)
        if not near_jump:
            steady_w.append(w)
    omega_std = _sample_std(steady_w)

    max_spike = None
    for jt in jump_times:
        pre = [s['w'] for s in samples if s.get('w') is not None and jt - 0.20 <= s['t'] < jt - 0.01]
        post = [s['w'] for s in samples if s.get('w') is not None and jt <= s['t'] <= jt + 0.15]
        if pre and post:
            baseline = sum(pre) / len(pre)
            spike = max(abs(v - baseline) for v in post)
            max_spike = spike if max_spike is None else max(max_spike, spike)

    # 2. Predicted vs true/observed position (RMSE, lag, jitter)
    pred_key = f'pred_{axis}'
    meas_key = f'meas_{axis}'
    true_key = f'true_{axis}'
    wrap = axis == 'yaw'

    p_times, p_vals, r_vals = [], [], []
    for s in samples:
        pv = s.get(pred_key)
        rv = s.get(true_key) if s.get(true_key) is not None else s.get(meas_key)
        if pv is not None and rv is not None:
            p_times.append(s['t'])
            p_vals.append(pv)
            r_vals.append(rv)

    pos_rmse = None
    lag_ms = None
    jitter = None
    if p_vals:
        errs = [(_wrap_pi(p - r) if wrap else (p - r)) for p, r in zip(p_vals, r_vals)]
        pos_rmse = math.sqrt(sum(e * e for e in errs) / len(errs))
        lag_ms = _estimate_lag_ms(p_times, p_vals, r_vals, wrap=wrap)
        if len(p_vals) >= 4:
            diffs = []
            for i in range(1, len(p_vals) - 1):
                if wrap:
                    d1 = _wrap_pi(p_vals[i] - p_vals[i - 1])
                    d2 = _wrap_pi(p_vals[i + 1] - p_vals[i])
                    diffs.append(d2 - d1)
                else:
                    diffs.append(p_vals[i + 1] - 2.0 * p_vals[i] + p_vals[i - 1])
            jitter = math.sqrt(sum(d * d for d in diffs) / len(diffs))

    # 3. Speed-change settling time & overshoot
    w_times, w_est, w_ref = [], [], []
    has_true_w = True
    for s in samples:
        if s.get('w') is not None:
            w_times.append(s['t'])
            w_est.append(s['w'])
            if s.get('true_w') is not None:
                w_ref.append(s['true_w'])
            else:
                has_true_w = False
    settle_ms, overshoot_pct = _compute_step_metrics(
        w_times, w_est, w_ref if (has_true_w and len(w_ref) == len(w_est)) else None
    )

    return {
        'count': len(samples),
        'axis': axis,
        'omega_std': omega_std,
        'jump_count': len(jump_times),
        'max_jump_spike': max_spike,
        'pos_rmse': pos_rmse,
        'lag_ms': lag_ms,
        'jitter': jitter,
        'settle_ms': settle_ms,
        'overshoot_pct': overshoot_pct,
    }


def parse_ekf_payload(data, *, fallback_t=0.0):
    """Normalize a Plotter / simulation JSON dict into an EKF sample."""
    if not isinstance(data, dict):
        return None
    w = _pick(data, 'w', 'omega', 'ekf_w', 'target_w')
    pred_yaw = _pick(data, 'pred_yaw', 'ekf_yaw', 'target_yaw', 'plan_yaw')
    meas_yaw = _pick(data, 'meas_yaw', 'obs_yaw', 'armor_yaw')
    true_yaw = _pick(data, 'true_yaw', 'gt_yaw')
    pred_x = _pick(data, 'pred_x', 'ekf_x', 'target_x')
    meas_x = _pick(data, 'meas_x', 'obs_x', 'armor_x')
    true_x = _pick(data, 'true_x', 'gt_x')
    pred_y = _pick(data, 'pred_y', 'ekf_y', 'target_y')
    meas_y = _pick(data, 'meas_y', 'obs_y', 'armor_y')
    true_y = _pick(data, 'true_y', 'gt_y')
    pred_z = _pick(data, 'pred_z', 'ekf_z', 'target_z')
    meas_z = _pick(data, 'meas_z', 'obs_z', 'armor_z')
    true_z = _pick(data, 'true_z', 'gt_z')
    true_w = _pick(data, 'true_w', 'gt_w')

    if all(v is None for v in (w, pred_yaw, meas_yaw, true_yaw, pred_x, meas_x, pred_y, meas_y, pred_z, meas_z)):
        return None

    t_val = _pick(data, 't', 'time', 'timestamp')
    t = t_val if (t_val is not None and t_val >= 0.0) else float(fallback_t)
    jumped_raw = data.get('jumped', data.get('plate_switch', data.get('is_switch', 0)))
    jumped = bool(jumped_raw) and str(jumped_raw).strip().lower() not in ('0', 'false', '')
    armor_id = data.get('armor_id', data.get('last_id'))
    try:
        armor_id = int(armor_id) if armor_id is not None else None
    except (TypeError, ValueError):
        armor_id = None

    return {
        't': t,
        'w': w,
        'true_w': true_w,
        'jumped': jumped,
        'armor_id': armor_id,
        'pred_yaw': pred_yaw,
        'meas_yaw': meas_yaw,
        'true_yaw': true_yaw,
        'pred_x': pred_x,
        'meas_x': meas_x,
        'true_x': true_x,
        'pred_y': pred_y,
        'meas_y': meas_y,
        'true_y': true_y,
        'pred_z': pred_z,
        'meas_z': meas_z,
        'true_z': true_z,
    }


class EkfStore:
    """Thread-safe bounded ring buffer for EKF diagnostic samples."""

    def __init__(self, source='等待 EKF UDP (9870)', capacity=12000):
        self.source = source
        self.samples = deque(maxlen=max(100, int(capacity)))
        self.lock = threading.RLock()
        self.start = time.monotonic()
        self.seq = 0
        self.epoch = 0
        self.received_at = None

    def add(self, sample):
        if sample is None:
            return
        with self.lock:
            self.seq += 1
            item = dict(sample, seq=self.seq)
            self.samples.append(item)
            self.received_at = time.monotonic()

    def clear(self, source=None):
        with self.lock:
            self.epoch += 1
            self.samples.clear()
            self.start = time.monotonic()
            if source is not None:
                self.source = source

    def snapshot(self, since=0, *, axis='yaw', window=10.0):
        axis = axis if axis in ('yaw', 'x', 'y', 'z') else 'yaw'
        window = max(0.5, min(60.0, float(window)))
        with self.lock:
            selected = []
            for item in reversed(self.samples):
                if item['seq'] <= since:
                    break
                selected.append(item)
                if len(selected) >= 2000:
                    break
            selected.reverse()
            latest = self.samples[-1] if self.samples else None
            now_t = latest['t'] if latest is not None else max(0.0, time.monotonic() - self.start)
            recent = [s for s in self.samples if s['t'] >= now_t - window]
            source = self.source
            cursor = self.seq
            epoch = self.epoch
            retained = len(self.samples)
            age = None if self.received_at is None else max(0.0, time.monotonic() - self.received_at)

        diagnostics = analyze_ekf_window(recent, axis=axis)
        return {
            'source': source,
            'cursor': cursor,
            'epoch': epoch,
            'now': now_t,
            'retained': retained,
            'age': age,
            'latest': latest,
            'samples': selected,
            'diagnostics': diagnostics,
        }


class EkfUdpSource:
    """UDP JSON listener for EKF telemetry (default port 9870)."""

    def __init__(self, store, host='0.0.0.0', port=9870, source_ip=None):
        self.store = store
        self.host = host
        self.source_ip = source_ip
        self.invalid = 0
        self.foreign = 0
        self.packets = 0
        self.peer = None
        self.error = None
        self.stop_event = threading.Event()
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
            self.socket.bind((host, int(port)))
            self.socket.settimeout(0.2)
            self.port = self.socket.getsockname()[1]
        except OSError:
            self.socket.close()
            raise
        self.store.source = f'EKF UDP · {host}:{self.port}'
        self.thread = threading.Thread(target=self._run, name='serial-monitor-ekf-udp', daemon=True)
        self.thread.start()

    def _run(self):
        try:
            while not self.stop_event.is_set():
                try:
                    raw, addr = self.socket.recvfrom(65535)
                except socket.timeout:
                    continue
                except OSError as exc:
                    if not self.stop_event.is_set():
                        self.error = str(exc)
                    break
                if self.source_ip and addr[0] != self.source_ip:
                    self.foreign += 1
                    continue
                self.peer = f'{addr[0]}:{addr[1]}'
                try:
                    data = json.loads(raw.decode('utf-8'))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self.invalid += 1
                    continue
                fallback_t = max(0.0, time.monotonic() - self.store.start)
                sample = parse_ekf_payload(data, fallback_t=fallback_t)
                if sample is None:
                    self.invalid += 1
                    continue
                self.packets += 1
                self.store.add(sample)
        finally:
            try:
                self.socket.close()
            except OSError:
                pass

    def snapshot(self):
        return {
            'host': self.host,
            'port': self.port,
            'source_ip': self.source_ip,
            'peer': self.peer,
            'packets': self.packets,
            'invalid': self.invalid,
            'foreign': self.foreign,
            'error': self.error,
            'running': self.thread.is_alive() and not self.stop_event.is_set() and not self.error,
        }

    def close(self):
        self.stop_event.set()
        try:
            self.socket.close()
        except OSError:
            pass
        if self.thread.is_alive():
            self.thread.join(timeout=1.0)


def ekf_demo_loop(store, stop):
    """Generate a synthetic EKF stream showing steady spin, plate switches, and speed steps."""
    started = time.monotonic()
    last_plate = 0
    omega_est = 3.0
    omega_vel = 0.0
    pred_yaw = 0.0
    last_t = 0.0
    while not stop.is_set():
        t = time.monotonic() - started
        dt = max(0.005, min(0.05, t - last_t))
        last_t = t

        # 8-second cycle: steady 3.0 rad/s -> sudden step to 6.0 rad/s -> back to 3.0
        cycle = t % 8.0
        true_w = 3.0 if cycle < 4.0 else 6.0
        true_yaw = math.sin(t * 0.9) * 0.55

        # Plate switch every ~1.25s with a small damped transient spike in omega_est
        plate = int(t / 1.25) % 4
        jumped = plate != last_plate
        last_plate = plate
        if jumped:
            omega_est += 0.45

        # Second-order damped tracking of true_w (small overshoot + settling)
        acc = 28.0 * (true_w - omega_est) - 7.5 * omega_vel
        omega_vel += acc * dt
        omega_est += omega_vel * dt

        # Slight ~25ms lag + small noise on predicted yaw vs true/observed yaw
        meas_yaw = true_yaw + 0.004 * math.sin(t * 37.0)
        pred_yaw += (true_yaw - pred_yaw) * min(1.0, dt * 18.0)

        store.add({
            't': t,
            'w': omega_est,
            'true_w': true_w,
            'jumped': jumped,
            'armor_id': plate,
            'pred_yaw': pred_yaw,
            'meas_yaw': meas_yaw,
            'true_yaw': true_yaw,
            'pred_x': 3.2 + 0.25 * math.cos(pred_yaw),
            'meas_x': 3.2 + 0.25 * math.cos(meas_yaw),
            'true_x': 3.2 + 0.25 * math.cos(true_yaw),
            'pred_y': 0.25 * math.sin(pred_yaw),
            'meas_y': 0.25 * math.sin(meas_yaw),
            'true_y': 0.25 * math.sin(true_yaw),
            'pred_z': 0.12 + 0.02 * math.sin(t * 1.1),
            'meas_z': 0.12 + 0.02 * math.sin(t * 1.1) + 0.002 * math.cos(t * 29.0),
            'true_z': 0.12 + 0.02 * math.sin(t * 1.1),
        })
        stop.wait(0.02)

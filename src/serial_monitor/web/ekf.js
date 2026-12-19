'use strict';
/* RM Serial Monitor EKF 3-curve stability diagnostic panel (omega/jumps, pred vs ref, residual/settling). */

(() => {
  const $ = id => document.getElementById(id);
  const toggleBtn = $('ekf-toggle');
  const panel = $('ekf-panel');
  if (!toggleBtn || !panel) return;

  const axisSel = $('ekf-axis');
  const winSel = $('ekf-window');
  const pauseBtn = $('ekf-pause');
  const clearBtn = $('ekf-clear');

  const cOmega = $('ekf-chart-omega');
  const cPos = $('ekf-chart-pos');
  const cErr = $('ekf-chart-err');

  const state = {
    open: false,
    paused: false,
    cursor: 0,
    epoch: -1,
    samples: [],
    latest: null,
    diagnostics: null,
    source: '等待 EKF UDP (9870)',
    now: 0,
    inflight: false,
  };

  function fmt(v, digits = 3, unit = '') {
    if (v === null || v === undefined || !Number.isFinite(v)) return '—';
    return v.toFixed(digits) + unit;
  }

  function wrapPi(a) {
    let r = (a + Math.PI) % (2 * Math.PI);
    if (r < 0) r += 2 * Math.PI;
    return r - Math.PI;
  }

  function axisScale(axis) {
    return axis === 'yaw' ? 180 / Math.PI : 1;
  }

  function axisUnit(axis) {
    return axis === 'yaw' ? '°' : ' m';
  }

  function trimSamples() {
    const win = Number(winSel.value) || 10;
    const cutoff = state.now - Math.max(win * 1.5, 20);
    let drop = 0;
    while (drop < state.samples.length && state.samples[drop].t < cutoff) drop++;
    if (drop > 0) state.samples.splice(0, drop);
    if (state.samples.length > 6000) state.samples.splice(0, state.samples.length - 6000);
  }

  function updateReadouts() {
    const d = state.diagnostics || {};
    const axis = axisSel.value || 'yaw';
    const scale = axisScale(axis);
    const unit = axisUnit(axis);

    const wNow = state.latest && Number.isFinite(state.latest.w) ? state.latest.w : null;
    $('ekf-omega-now').textContent = fmt(wNow, 2, ' rad/s');
    $('ekf-omega-std').textContent = fmt(d.omega_std, 3, ' rad/s');
    $('ekf-jump-spike').textContent = fmt(d.max_jump_spike, 2, ' rad/s');
    $('ekf-jump-count').textContent = String(d.jump_count || 0);

    $('ekf-pos-rmse').textContent = d.pos_rmse != null ? fmt(d.pos_rmse * scale, 3, unit) : '—';
    $('ekf-lag-ms').textContent = fmt(d.lag_ms, 1, ' ms');
    $('ekf-jitter').textContent = d.jitter != null ? fmt(d.jitter * scale, 4, unit) : '—';

    $('ekf-settle-ms').textContent = fmt(d.settle_ms, 0, ' ms');
    $('ekf-overshoot').textContent = fmt(d.overshoot_pct, 1, '%');
    $('ekf-source').textContent = state.source || '—';

    // Quick stability verdict badges on the 3 cards
    const spikeWarn = d.max_jump_spike != null && d.max_jump_spike > 1.5;
    $('ekf-jump-spike').className = spikeWarn ? 'ekf-warn' : '';
    const lagWarn = d.lag_ms != null && Math.abs(d.lag_ms) > 35;
    $('ekf-lag-ms').className = lagWarn ? 'ekf-warn' : '';
    const overWarn = d.overshoot_pct != null && d.overshoot_pct > 25;
    $('ekf-overshoot').className = overWarn ? 'ekf-warn' : '';
  }

  function resizeCanvas(canvas) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(200, Math.round(rect.width));
    const h = Math.max(120, Math.round(rect.height));
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h };
  }

  function drawPlot(canvas, seriesList, jumpTimes, { tMin, tMax, unit = '', zeroLine = false }) {
    const { ctx, w, h } = resizeCanvas(canvas);
    const pad = { l: 54, r: 14, t: 10, b: 22 };
    const pw = Math.max(10, w - pad.l - pad.r);
    const ph = Math.max(10, h - pad.t - pad.b);

    ctx.fillStyle = '#0d1624';
    ctx.fillRect(0, 0, w, h);

    let yMin = Infinity;
    let yMax = -Infinity;
    for (const s of seriesList) {
      for (const pt of s.points) {
        if (pt.t < tMin || pt.t > tMax || !Number.isFinite(pt.y)) continue;
        if (pt.y < yMin) yMin = pt.y;
        if (pt.y > yMax) yMax = pt.y;
      }
    }
    if (zeroLine) {
      yMin = Math.min(yMin, 0);
      yMax = Math.max(yMax, 0);
    }
    if (!Number.isFinite(yMin) || !Number.isFinite(yMax)) {
      yMin = -1;
      yMax = 1;
    } else if (Math.abs(yMax - yMin) < 1e-6) {
      yMin -= 0.5;
      yMax += 0.5;
    } else {
      const margin = (yMax - yMin) * 0.12;
      yMin -= margin;
      yMax += margin;
    }

    const toX = t => pad.l + ((t - tMin) / Math.max(1e-6, tMax - tMin)) * pw;
    const toY = y => pad.t + ph - ((y - yMin) / Math.max(1e-9, yMax - yMin)) * ph;

    // Grid
    ctx.strokeStyle = '#1e2c40';
    ctx.lineWidth = 1;
    ctx.font = '10.5px Consolas, monospace';
    ctx.fillStyle = '#7e93ae';
    for (let i = 0; i <= 4; i++) {
      const frac = i / 4;
      const y = pad.t + frac * ph;
      const val = yMax - frac * (yMax - yMin);
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(pad.l + pw, y);
      ctx.stroke();
      ctx.fillText(val.toFixed(2), 4, y + 3.5);
    }
    for (let i = 0; i <= 4; i++) {
      const frac = i / 4;
      const x = pad.l + frac * pw;
      const tv = tMin + frac * (tMax - tMin);
      ctx.beginPath();
      ctx.moveTo(x, pad.t);
      ctx.lineTo(x, pad.t + ph);
      ctx.stroke();
      ctx.fillText(tv.toFixed(1) + 's', Math.min(w - 38, Math.max(pad.l, x - 14)), h - 6);
    }

    if (zeroLine && yMin <= 0 && yMax >= 0) {
      const zy = toY(0);
      ctx.strokeStyle = '#475f7d';
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(pad.l, zy);
      ctx.lineTo(pad.l + pw, zy);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Plate-switch vertical jump markers
    if (jumpTimes.length) {
      ctx.strokeStyle = 'rgba(255, 107, 129, 0.65)';
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      for (const jt of jumpTimes) {
        if (jt < tMin || jt > tMax) continue;
        const x = toX(jt);
        ctx.beginPath();
        ctx.moveTo(x, pad.t);
        ctx.lineTo(x, pad.t + ph);
        ctx.stroke();
      }
      ctx.setLineDash([]);
    }

    // Series curves
    for (const s of seriesList) {
      ctx.strokeStyle = s.color;
      ctx.lineWidth = s.width || 1.6;
      if (s.dash) ctx.setLineDash(s.dash);
      let drawing = false;
      let prevT = -Infinity;
      ctx.beginPath();
      for (const pt of s.points) {
        if (pt.t < tMin || pt.t > tMax || !Number.isFinite(pt.y)) {
          drawing = false;
          continue;
        }
        const x = toX(pt.t);
        const y = toY(pt.y);
        if (!drawing || pt.t - prevT > 0.35) {
          ctx.moveTo(x, y);
          drawing = true;
        } else {
          ctx.lineTo(x, y);
        }
        prevT = pt.t;
      }
      ctx.stroke();
      ctx.setLineDash([]);
    }

    if (!seriesList.some(s => s.points.some(p => p.t >= tMin && p.t <= tMax))) {
      ctx.fillStyle = '#6f85a0';
      ctx.font = '12px "Microsoft YaHei", sans-serif';
      ctx.fillText('等待 EKF UDP 数据（默认端口 9870，或以 --demo 启动查看演示波形）', pad.l + 14, pad.t + ph / 2);
    } else if (unit) {
      ctx.fillStyle = '#7e93ae';
      ctx.font = '10.5px Consolas, monospace';
      ctx.fillText(unit, pad.l + pw - 36, pad.t + 12);
    }
  }

  function renderCharts() {
    if (!state.open) return;
    const win = Number(winSel.value) || 10;
    const tMax = state.now > 0 ? state.now : win;
    const tMin = Math.max(0, tMax - win);
    const axis = axisSel.value || 'yaw';
    const scale = axisScale(axis);
    const unit = axisUnit(axis).trim();
    const wrap = axis === 'yaw';

    const predKey = 'pred_' + axis;
    const measKey = 'meas_' + axis;
    const trueKey = 'true_' + axis;

    const wPts = [];
    const twPts = [];
    const predPts = [];
    const refPts = [];
    const errPts = [];
    const jumps = [];

    for (const s of state.samples) {
      if (s.t < tMin - 0.5 || s.t > tMax + 0.1) continue;
      if (s.jumped) jumps.push(s.t);
      if (Number.isFinite(s.w)) wPts.push({ t: s.t, y: s.w });
      if (Number.isFinite(s.true_w)) twPts.push({ t: s.t, y: s.true_w });
      const pv = s[predKey];
      const rv = Number.isFinite(s[trueKey]) ? s[trueKey] : s[measKey];
      if (Number.isFinite(pv)) predPts.push({ t: s.t, y: pv * scale });
      if (Number.isFinite(rv)) refPts.push({ t: s.t, y: rv * scale });
      if (Number.isFinite(pv) && Number.isFinite(rv)) {
        const diff = wrap ? wrapPi(pv - rv) : (pv - rv);
        errPts.push({ t: s.t, y: diff * scale });
      }
    }

    drawPlot(cOmega, [
      { points: twPts, color: '#f4bb68', width: 1.4, dash: [5, 4] },
      { points: wPts, color: '#38d9b6', width: 1.8 },
    ], jumps, { tMin, tMax, unit: 'rad/s', zeroLine: true });

    drawPlot(cPos, [
      { points: refPts, color: '#38d9b6', width: 1.5, dash: [4, 3] },
      { points: predPts, color: '#61b7ff', width: 1.8 },
    ], jumps, { tMin, tMax, unit });

    drawPlot(cErr, [
      { points: errPts, color: '#b794f4', width: 1.6 },
    ], jumps, { tMin, tMax, unit, zeroLine: true });
  }

  async function poll() {
    if (state.inflight || state.paused) return;
    state.inflight = true;
    try {
      const axis = encodeURIComponent(axisSel.value || 'yaw');
      const win = encodeURIComponent(winSel.value || '10');
      const res = await fetch(`/api/ekf?since=${state.cursor}&axis=${axis}&window=${win}`, { cache: 'no-store' });
      if (!res.ok) return;
      const data = await res.json();
      if (data.epoch !== state.epoch) {
        state.epoch = data.epoch;
        state.samples = [];
        state.cursor = 0;
      }
      if (Array.isArray(data.samples) && data.samples.length) {
        for (const item of data.samples) state.samples.push(item);
      }
      state.cursor = data.cursor || state.cursor;
      state.latest = data.latest || state.latest;
      state.diagnostics = data.diagnostics || null;
      state.source = data.source || state.source;
      state.now = Number.isFinite(data.now) ? data.now : state.now;
      trimSamples();

      const active = (data.retained || 0) > 0;
      toggleBtn.textContent = active && !state.open ? 'EKF 诊断 ●' : 'EKF 诊断';

      if (state.open) {
        updateReadouts();
        renderCharts();
      }
    } catch (_err) {
      // Keep polling quietly; serial monitor remains unaffected.
    } finally {
      state.inflight = false;
    }
  }

  toggleBtn.addEventListener('click', () => {
    state.open = !state.open;
    panel.hidden = !state.open;
    toggleBtn.classList.toggle('active', state.open);
    if (state.open) {
      toggleBtn.textContent = 'EKF 诊断';
      updateReadouts();
      renderCharts();
      poll();
    }
  });

  pauseBtn.addEventListener('click', () => {
    state.paused = !state.paused;
    pauseBtn.classList.toggle('active', state.paused);
    pauseBtn.textContent = state.paused ? '继续' : '暂停';
  });

  clearBtn.addEventListener('click', async () => {
    state.samples = [];
    state.cursor = 0;
    state.latest = null;
    state.diagnostics = null;
    try {
      await fetch('/api/ekf/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    } catch (_err) { /* ignore */ }
    updateReadouts();
    renderCharts();
  });

  axisSel.addEventListener('change', () => { renderCharts(); poll(); });
  winSel.addEventListener('change', () => { renderCharts(); poll(); });
  window.addEventListener('resize', () => { if (state.open) renderCharts(); });

  setInterval(() => {
    if (state.open) poll();
  }, 100);
  setInterval(() => {
    if (!state.open) poll();
  }, 1500);
})();

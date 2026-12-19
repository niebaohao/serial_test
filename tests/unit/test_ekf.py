import json
import math
import socket
import threading
import time
import unittest
from urllib.request import Request, urlopen

from serial_monitor.application import Application
from serial_monitor.communication.ekf_source import (
    EkfStore,
    EkfUdpSource,
    analyze_ekf_window,
    parse_ekf_payload,
)
from serial_monitor.server.http_server import create_server


class EkfDiagnosticsTests(unittest.TestCase):
    def test_parse_payload_accepts_plotter_fields_and_rejects_empty(self):
        self.assertIsNone(parse_ekf_payload({}))
        self.assertIsNone(parse_ekf_payload({'foo': 'bar'}))
        sample = parse_ekf_payload({
            't': 1.25,
            'w': 3.5,
            'jumped': 1,
            'armor_id': 2,
            'pred_yaw': 0.2,
            'meas_yaw': 0.18,
            'pred_x': float('nan'),
        })
        self.assertIsNotNone(sample)
        self.assertAlmostEqual(sample['t'], 1.25)
        self.assertAlmostEqual(sample['w'], 3.5)
        self.assertTrue(sample['jumped'])
        self.assertEqual(sample['armor_id'], 2)
        self.assertIsNone(sample['pred_x'])

    def test_omega_spike_and_steady_std_exclude_jump_window(self):
        samples = []
        for i in range(100):
            t = i * 0.02
            jumped = (i == 50)
            # Steady 3.0 rad/s, with a +2.2 rad/s spike right at plate switch
            w = 3.0 + (2.2 if i == 50 else (1.1 if i == 51 else 0.0))
            samples.append({'t': t, 'w': w, 'jumped': jumped})
        diag = analyze_ekf_window(samples, axis='yaw')
        self.assertEqual(diag['jump_count'], 1)
        self.assertIsNotNone(diag['max_jump_spike'])
        self.assertAlmostEqual(diag['max_jump_spike'], 2.2, places=2)
        self.assertIsNotNone(diag['omega_std'])
        self.assertLess(diag['omega_std'], 0.01)

    def test_lag_and_step_overshoot_metrics(self):
        samples = []
        # 50 Hz samples over 3 seconds: pred_yaw lags true_yaw by 40 ms (2 samples)
        # and omega steps from 2.0 to 5.0 at t=1.0s with ~20% overshoot
        for i in range(150):
            t = i * 0.02
            true_yaw = 0.5 * math.sin(2.5 * t)
            pred_yaw = 0.5 * math.sin(2.5 * (t - 0.04))
            true_w = 2.0 if t < 1.0 else 5.0
            if t < 1.0:
                est_w = 2.0
            else:
                dt = t - 1.0
                # Underdamped response: ~20% overshoot, settles within ~0.4s
                est_w = 5.0 - 3.0 * math.exp(-7.0 * dt) * (math.cos(10.0 * dt) + 0.3 * math.sin(10.0 * dt))
            samples.append({
                't': t,
                'w': est_w,
                'true_w': true_w,
                'jumped': False,
                'pred_yaw': pred_yaw,
                'true_yaw': true_yaw,
            })
        diag = analyze_ekf_window(samples, axis='yaw')
        self.assertIsNotNone(diag['lag_ms'])
        self.assertAlmostEqual(diag['lag_ms'], 40.0, delta=25.0)
        self.assertIsNotNone(diag['pos_rmse'])
        self.assertGreater(diag['pos_rmse'], 0.01)
        self.assertIsNotNone(diag['settle_ms'])
        self.assertLess(diag['settle_ms'], 800.0)
        self.assertIsNotNone(diag['overshoot_pct'])
        self.assertGreater(diag['overshoot_pct'], 5.0)

    def test_ekf_udp_and_http_api_roundtrip(self):
        app = Application(demo=False)
        server = create_server(app, '127.0.0.1', 0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            udp_info = app.start_ekf_udp(host='127.0.0.1', port=0, source_ip='127.0.0.1')
            ekf_port = udp_info['port']
            for i in range(5):
                payload = json.dumps({
                    't': i * 0.02,
                    'w': 4.0,
                    'jumped': 1 if i == 2 else 0,
                    'pred_yaw': 0.1 * i,
                    'meas_yaw': 0.1 * i - 0.01,
                }).encode('utf-8')
                sender.sendto(payload, ('127.0.0.1', ekf_port))

            deadline = time.monotonic() + 2.0
            data = None
            while time.monotonic() < deadline:
                with urlopen(f'http://127.0.0.1:{port}/api/ekf?since=0&axis=yaw&window=10') as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                if data['retained'] >= 5:
                    break
                time.sleep(0.02)
            self.assertIsNotNone(data)
            self.assertEqual(data['retained'], 5)
            self.assertEqual(data['diagnostics']['jump_count'], 1)

            req = Request(f'http://127.0.0.1:{port}/api/ekf/clear', data=b'{}',
                          headers={'Content-Type': 'application/json'}, method='POST')
            with urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
            with urlopen(f'http://127.0.0.1:{port}/api/ekf?since=0') as resp:
                cleared = json.loads(resp.read().decode('utf-8'))
            self.assertEqual(cleared['retained'], 0)
        finally:
            sender.close()
            server.shutdown()
            server.server_close()
            app.close()


if __name__ == '__main__':
    unittest.main()

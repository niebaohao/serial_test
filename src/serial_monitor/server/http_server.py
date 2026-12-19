"""Embedded HTTP/SSE server exposing telemetry snapshots, replay, export, and web assets."""
import argparse
import importlib.resources
import json
import re
import sys
import tempfile
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from ..application import Application

WEB = importlib.resources.files('serial_monitor').joinpath('web')


def _read_web_asset(name):
    return WEB.joinpath(name).read_bytes()


def _has_web_asset(name):
    return WEB.joinpath(name).is_file()


class SerialHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    protocol_version = 'HTTP/1.1'

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


NATIVE_ACTIONS = {
    '/api/native/save': 'save',
    '/api/native/record/start': 'record-start',
    '/api/native/record/stop': 'record-stop',
    '/api/native/decode': 'decode',
    '/api/native/open': 'open',
    '/api/native/replay': 'replay',
    '/api/native/udp/resume': 'udp-resume',
}


def create_server(app, host='127.0.0.1', port=8765):
    return SerialHTTPServer((host, port), make_handler(app))


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def respond(self, body, mime='application/json; charset=utf-8', status=200, extra=None):
            if not isinstance(body, bytes):
                body = json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def write_chunk(self, data):
            self.wfile.write(f'{len(data):X}\r\n'.encode() + data + b'\r\n')

        def stream_events(self, query):
            qs = parse_qs(query)
            try:
                since = max(0, int(qs.get('since', ['0'])[0]))
            except ValueError:
                return self.respond({'error': '无效游标'}, status=400)
            lite = qs.get('lite', ['0'])[0] == '1'
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('X-Accel-Buffering', 'no')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            self.close_connection = True
            interval = 1. / max(20., min(240., float(getattr(app, 'push_hz', 60.))))
            with app.store.lock:
                epoch = app.store.epoch
                backlog = app.store.seq != since
            sent_at = 0.
            try:
                self.write_chunk(b'retry: 500\n\n')
                state = app.snapshot(since, lite=lite) if backlog else None
                while True:
                    if state is None:
                        now = time.monotonic()
                        wait = interval if not sent_at else max(.001, min(interval, sent_at + interval - now))
                        state = app.stream_event(since, wait, lite=lite)
                    changed = state['cursor'] != since or state.get('epoch') != epoch
                    if changed:
                        delay = sent_at + interval - time.monotonic() if sent_at else 0.
                        if delay > 0:
                            time.sleep(delay)
                            state = app.snapshot(since, lite=lite)
                            changed = state['cursor'] != since or state.get('epoch') != epoch
                        if changed:
                            since, epoch = state['cursor'], state.get('epoch')
                            payload = json.dumps(state, allow_nan=False, separators=(',', ':')).encode()
                            self.write_chunk(b'id: ' + str(since).encode() +
                                             b'\nevent: data\ndata: ' + payload + b'\n\n')
                            sent_at = time.monotonic()
                        state = None
                        continue
                    if time.monotonic() - sent_at >= 1.:
                        self.write_chunk(b': keepalive\n\n')
                        sent_at = time.monotonic()
                    state = None
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        def native_action(self, path):
            action = NATIVE_ACTIONS.get(path)
            if action is None:
                return self.send_error(404)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 1024 * 1024:
                    raise ValueError('请求过长')
                payload = {}
                if length:
                    if not self.headers.get('Content-Type', '').startswith('application/json'):
                        self.close_connection = True
                        return self.respond({'error': '需要 application/json'}, status=415)
                    payload = json.loads(self.rfile.read(length))
                    if not isinstance(payload, dict):
                        raise ValueError('请求必须是对象')
                result = app.handle_native(action, payload)
            except FileExistsError as exc:
                return self.respond({'error': str(exc)}, status=409)
            except (ValueError, OSError, ImportError, RuntimeError, TypeError) as exc:
                return self.respond({'error': str(exc)}, status=400)
            if isinstance(result, dict) and result.get('cancelled'):
                return self.respond(result)
            if action in ('record-start', 'record-stop'):
                if isinstance(result, dict) and 'recording' in result:
                    return self.respond(result)
                return self.respond({'recording': result})
            return self.respond({} if result is None else result)

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == '/api/stream':
                return self.stream_events(parsed.query)
            if parsed.path == '/api/native/status':
                return self.respond(app.native_status())
            if parsed.path == '/api/data':
                qs = parse_qs(parsed.query)
                try:
                    since = max(0, int(qs.get('since', ['0'])[0]))
                except ValueError:
                    return self.respond({'error': '无效游标'}, status=400)
                return self.respond(app.snapshot(since, lite=qs.get('lite', ['0'])[0] == '1'))
            if parsed.path == '/api/ekf':
                qs = parse_qs(parsed.query)
                try:
                    since = max(0, int(qs.get('since', ['0'])[0]))
                    window = float(qs.get('window', ['10'])[0])
                except ValueError:
                    return self.respond({'error': '无效参数'}, status=400)
                axis = qs.get('axis', ['yaw'])[0]
                return self.respond(app.ekf_snapshot(since, axis=axis, window=window))
            if parsed.path == '/api/latency':
                return self.respond(app.latency_snapshot())
            if parsed.path == '/api/analysis':
                query = parse_qs(parsed.query)
                try:
                    start = float(query['start'][0]) if 'start' in query else None
                    end = float(query['end'][0]) if 'end' in query else None
                    return self.respond(app.analysis_snapshot(start, end))
                except ValueError as exc:
                    return self.respond({'error': str(exc)}, status=400)
            if parsed.path == '/api/export.csv':
                return self.respond(app.store.export(), 'text/csv; charset=utf-8',
                                    extra={'Content-Disposition': 'attachment; filename="serial-monitor-telemetry.csv"'})
            if parsed.path in ('/', '/index.html', '/app.js', '/native.js', '/ekf.js', '/style.css'):
                name = 'index.html' if parsed.path == '/' else parsed.path[1:]
                mime = {'html': 'text/html', 'js': 'text/javascript', 'css': 'text/css'}[name.rsplit('.', 1)[1]]
                return self.respond(_read_web_asset(name), mime + '; charset=utf-8')
            name = parsed.path[1:]
            if re.fullmatch(r'[A-Za-z0-9_-]+\.(?:js|css|html|png|svg|ico|jpg|jpeg|woff2?|map)', name) and _has_web_asset(name):
                mime = {'html': 'text/html', 'js': 'text/javascript', 'css': 'text/css',
                        'png': 'image/png', 'svg': 'image/svg+xml', 'ico': 'image/x-icon',
                        'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'woff': 'font/woff',
                        'woff2': 'font/woff2', 'map': 'application/json'}[name.rsplit('.', 1)[1]]
                return self.respond(_read_web_asset(name), mime + '; charset=utf-8')
            self.send_error(404)

        def do_POST(self):
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + self.headers.get('Host', ''):
                self.close_connection = True
                return self.respond({'error': '拒绝跨站串口操作'}, status=403)
            path = urlparse(self.path).path
            if path in NATIVE_ACTIONS:
                return self.native_action(path)
            if path == '/api/ekf/clear':
                return self.respond(app.clear_ekf())
            if app.demo:
                self.close_connection = True
                return self.respond({'error': '演示模式不载入其他数据'}, status=409)
            upload = None
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if self.path == '/api/replay/file':
                    if not 1 <= length <= 128 * 1024 * 1024:
                        self.close_connection = True
                        raise ValueError('请选择 128 MB 以内的原版 RMSE .bin 日志；大文件可用 --replay')
                    upload = tempfile.TemporaryDirectory(prefix='serial-monitor-replay-')
                    tmp = Path(upload.name) / 'capture.bin'
                    remaining = length
                    with tmp.open('wb') as output:
                        while remaining:
                            chunk = self.rfile.read(min(65536, remaining))
                            if not chunk:
                                raise ValueError('日志上传不完整')
                            output.write(chunk)
                            remaining -= len(chunk)
                    result = app.start_replay(tmp, upload, unquote(self.headers.get('X-File-Name', 'capture.bin')))
                    upload = None
                    return self.respond(result)
                if not self.headers.get('Content-Type', '').startswith('application/json'):
                    self.close_connection = True
                    return self.respond({'error': '需要 application/json'}, status=415)
                if not 0 <= length <= 4096:
                    self.close_connection = True
                    raise ValueError('请求过长')
                args = json.loads(self.rfile.read(length))
                if not isinstance(args, dict):
                    raise ValueError('请求必须是对象')
                if self.path == '/api/stop':
                    app.stop()
                    return self.respond({'mode': app.mode})
                if self.path == '/api/replay/control':
                    return self.respond(app.replay_control(args.get('action'), args.get('speed')))
                self.send_error(404)
            except FileExistsError as exc:
                self.respond({'error': str(exc)}, status=409)
            except (ValueError, OSError, ImportError, RuntimeError, TypeError) as exc:
                self.respond({'error': str(exc)}, status=400)
            finally:
                if upload:
                    upload.cleanup()
    return Handler


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--demo', action='store_true', help='仅显示模拟数据')
    modes.add_argument('--replay', metavar='FILE', help='离线回放 RMSE .bin 日志')
    modes.add_argument('--udp', metavar='PORT', type=int, help='接收 SVL1/SVF1 二进制 UDP 遥测')
    parser.add_argument('--source-ip', metavar='IP', default=None, help='只接受指定 IPv4 来源的 UDP')
    parser.add_argument('--push-hz', type=float, default=60., metavar='HZ', help='SSE 推送率 (20–240 Hz)')
    parser.add_argument('--capacity', type=int, default=60000, metavar='N', help='波形缓存帧数')
    parser.add_argument('--http-port', type=int, default=8765)
    parser.add_argument('--host', default='127.0.0.1', help='HTTP 监听地址')
    parser.add_argument('--open', action='store_true', help='自动打开浏览器')
    args = parser.parse_args(argv)
    if args.source_ip and not args.udp:
        parser.error('--source-ip 需要同时指定 --udp')
    try:
        app = Application(args.demo, push_hz=args.push_hz, capacity=args.capacity)
    except (ValueError, OSError) as exc:
        parser.exit(1, f'初始化失败：{exc}\n')
    httpd = None
    try:
        httpd = create_server(app, args.host, args.http_port)
        if args.replay:
            app.start_replay(args.replay)
        elif args.udp:
            state = app.start_udp('0.0.0.0', args.udp, args.source_ip)
            print(f"UDP telemetry: listening on 0.0.0.0:{state['port']}", flush=True)
        url = f'http://127.0.0.1:{args.http_port}'
        print(f'RM Serial Monitor | {app.store.source}\nOpen {url}\nCtrl+C to exit.', flush=True)
        if args.open:
            webbrowser.open(url)
        httpd.serve_forever(poll_interval=.2)
    except (OSError, ValueError, ImportError, RuntimeError) as exc:
        parser.exit(1, f'无法启动：{exc}\n')
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        if httpd:
            httpd.server_close()




ServalHTTPServer = SerialHTTPServer

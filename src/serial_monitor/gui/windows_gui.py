#!/usr/bin/env python3
"""Windows/desktop receiver: binary UDP -> decode -> 2-chart GUI (QtWebEngine or --classic PyQtGraph)."""
import argparse
import ipaddress
import os
from pathlib import Path
import signal
import sys

from ..application import Application
from .desktop_window import apply_low_priority, run_desktop, webengine_available

CAPACITY_DEFAULT = 60000
CAPACITY_MIN = 10000
CAPACITY_MAX = 500000


def _stdio_utf8():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')


def _push_hz_value(text):
    value = str(text).strip().lower()
    if value == 'auto':
        return 'auto'
    try:
        hz = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError('--push-hz 需要 auto 或 20..240 的整数')
    if not 20 <= hz <= 240:
        raise argparse.ArgumentTypeError('--push-hz 必须在 20..240 之间（或 auto）')
    return hz


def main(argv=None):
    _stdio_utf8()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('--host', default='0.0.0.0', help='UDP 监听地址')
    parser.add_argument('--port', type=int, default=9871, help='UDP 端口')
    parser.add_argument('--ekf-port', type=int, default=9870,
                        help='EKF JSON 诊断 UDP 端口（默认 9870，设为 0 关闭）')
    parser.add_argument('--source-ip', help='仅接受指定 Jetson IPv4')
    parser.add_argument('--push-hz', type=_push_hz_value, default='auto', metavar='{auto|20..240}',
                        help='SSE 推送率（auto 跟随屏幕刷新上限 240 Hz）')
    parser.add_argument('--capacity', type=int, default=CAPACITY_DEFAULT, metavar='N',
                        help=f'历史帧缓存上限（{CAPACITY_MIN}..{CAPACITY_MAX}）')
    parser.add_argument('--no-low-priority', action='store_true', help='不降低 GUI 进程调度优先级')
    parser.add_argument('--classic', action='store_true', help='使用零 JSON 直连 PyQtGraph 经典双图窗口')
    parser.add_argument('--demo', action='store_true', help='使用模拟数据启动，不监听 UDP 端口')
    args = parser.parse_args(argv)

    if args.classic:
        from .native_scope import main as native_scope_main
        forwarded = ['--host', args.host, '--port', str(args.port)]
        if args.source_ip:
            forwarded.extend(['--source-ip', args.source_ip])
        return native_scope_main(forwarded)

    if not webengine_available():
        print('QtWebEngine 缺失，安装命令：py -3.11 -m pip install -e ".[gui]"\n'
              '也可加 --classic 使用 PyQtGraph 窗口，或加 --server 仅启动本地网页后端。',
              file=sys.stderr, flush=True)
        return 1

    capacity = max(CAPACITY_MIN, min(CAPACITY_MAX, args.capacity))
    if not args.no_low_priority:
        print(f'[GUI] {apply_low_priority()}', flush=True)

    push_hz_init = 240 if args.push_hz == 'auto' else args.push_hz
    if args.demo:
        app = Application(demo=True, capacity=capacity, push_hz=push_hz_init)
        title = 'RM Serial Monitor · RM 串口监控助手 (Demo)'
        print('RM Serial Monitor GUI · Demo mode', flush=True)
    else:
        if not 1 <= args.port <= 65535:
            parser.error('--port must be 1..65535')
        if not 0 <= args.ekf_port <= 65535:
            parser.error('--ekf-port must be 0..65535')
        source_ip = None
        if args.source_ip:
            try:
                source_ip = str(ipaddress.IPv4Address(args.source_ip))
            except ipaddress.AddressValueError:
                parser.error('--source-ip must be a valid IPv4 address')
        udp = dict(host=args.host, port=args.port)
        if source_ip:
            udp['source_ip'] = source_ip
        try:
            app = Application(udp=udp, capacity=capacity, push_hz=push_hz_init)
        except (OSError, ValueError) as exc:
            print(f'无法监听 UDP {args.host}:{args.port}：{exc}', file=sys.stderr, flush=True)
            return 1
        if args.ekf_port:
            try:
                app.start_ekf_udp(host=args.host, port=args.ekf_port, source_ip=source_ip)
            except (OSError, ValueError) as exc:
                print(f'[warn] 无法监听 EKF UDP {args.host}:{args.ekf_port}（串口监控不受影响）：{exc}',
                      file=sys.stderr, flush=True)
        title = 'RM Serial Monitor · RM 串口监控助手'
        print(f'RM Serial Monitor GUI · UDP {args.host}:{args.port}' + (f' (from {source_ip})' if source_ip else ''), flush=True)

    try:
        return run_desktop(app, title=title, push_hz=args.push_hz)
    finally:
        try:
            app.close()
        except Exception:
            pass


if __name__ == '__main__':
    def _terminate(_signum, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _terminate)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, ValueError, RuntimeError, TypeError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)

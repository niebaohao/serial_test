"""Unified CLI entry point for rm_serial_monitor."""
import signal
import sys


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)

    if args and args[0] == 'server':
        from .server.http_server import main as server_main
        return server_main(args[1:]) or 0
    if '--server' in args:
        rest = [item for item in args if item != '--server']
        from .server.http_server import main as server_main
        return server_main(rest) or 0
    if args and args[0] == 'gui':
        from .gui.windows_gui import main as gui_main
        return gui_main(args[1:]) or 0
    if args and args[0] == 'native':
        from .gui.native_scope import main as native_main
        return native_main(args[1:]) or 0
    if args and args[0] == 'offline':
        from .gui.offline_decode import main as offline_main
        return offline_main(args[1:]) or 0
    if args and args[0] == 'decode':
        from .storage.decoder import main as decode_main
        return decode_main(args[1:]) or 0
    if args and args[0] == 'bridge':
        from .integration.aim_bridge import main as bridge_main
        return bridge_main(args[1:]) or 0

    from .gui.windows_gui import main as gui_main
    return gui_main(args) or 0


if __name__ == '__main__':
    def _terminate(_signum, _frame):
        raise KeyboardInterrupt

    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, _terminate)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, ValueError, RuntimeError, TypeError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)

"""The driver's program, which daemontools runs on the GX device:

    python3 -m ion_venus_os /data/ion-venus-os/config.ini

It reads the configuration, starts the reader thread and runs GLib's main loop, which answers D-Bus and copies the
newest readings into the services every second. It logs to stderr, which daemontools' multilog keeps. SIGTERM, which
`svc -d` sends, stops it; so does SIGINT.

velib_python's modules (vedbus, ve_utils, settingsdevice) must be importable, from ext/velib_python, and so must
dbus-python and PyGObject, which Venus OS ships.
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from typing import Any

from . import __version__
from .config import ConfigError, load_config

EXIT_CONFIG = 2  # a bad command line or configuration file; argparse exits with it for a bad command line
UPDATE_INTERVAL = 1000  # milliseconds between copies of the readings into the services
_LOG_LEVELS = ("debug", "info", "warning", "error")
_LOGGER = logging.getLogger("ion_venus_os")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ion-venus-os", description="Publish iON Circuits relays and HANblue® meter readers on Venus OS's D-Bus."
    )
    parser.add_argument("config", help="the configuration file, with [driver], [relay N] and [hanblue N] sections")
    parser.add_argument(
        "--log-level", choices=_LOG_LEVELS, default="info", help="the least important messages to log (default: info)"
    )
    parser.add_argument("--check", action="store_true", help="check the configuration file, then exit")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=args.log_level.upper(), format="%(levelname)s %(name)s: %(message)s")
    if args.log_level != "debug":
        logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every request at INFO
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        _LOGGER.error("%s", exc)
        return EXIT_CONFIG
    if args.check:
        devices = f"{_count(len(config.relays), 'relay')} and {_hanblues(len(config.hanblues))}"
        print(f"{args.config}: the configuration is good, with {devices}.")
        return 0

    # Imported only now, since a check of the command line or the configuration needs neither D-Bus nor GLib.
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    from .driver import Driver

    DBusGMainLoop(set_as_default=True)
    loop = GLib.MainLoop()
    add_signal = _signal_adder(GLib)
    for number in (signal.SIGTERM, signal.SIGINT):
        add_signal(GLib.PRIORITY_HIGH, number, _quit, loop)
    driver = Driver(config)
    driver.start()
    GLib.timeout_add(UPDATE_INTERVAL, driver.tick)
    _LOGGER.info("ion-venus-os %s started for %s and %s", __version__, _count(len(config.relays), "relay"),
                 _hanblues(len(config.hanblues)))
    try:
        loop.run()
    finally:
        driver.stop()
        _LOGGER.info("Stopped")
    return 0


def _quit(loop: Any) -> bool:
    loop.quit()
    return False  # GLib removes the handler


def _signal_adder(glib: Any) -> Any:
    """GLib.unix_signal_add, under its new name where GLib has one. GLib 2.80 moved the Unix functions to GLibUnix and
    PyGObject warns about the old names, but Venus OS's GLib may be older. A PyGObject older than its GLib can also
    have GLibUnix without signal_add: PyGObject 3.48 with GLib 2.82 has only signal_add_full there."""
    import gi

    try:
        gi.require_version("GLibUnix", "2.0")
        from gi.repository import GLibUnix
    except (ImportError, ValueError):
        return glib.unix_signal_add
    return getattr(GLibUnix, "signal_add", None) or glib.unix_signal_add


def _count(number: int, thing: str) -> str:
    return f"{number} {thing}" if number == 1 else f"{number} {thing}s"


def _hanblues(number: int) -> str:
    """ "1 HANblue®" or "2 HANblue® meter readers": a registered name takes no plural s."""
    return f"{number} HANblue®" if number == 1 else f"{number} HANblue® meter readers"


if __name__ == "__main__":
    sys.exit(main())

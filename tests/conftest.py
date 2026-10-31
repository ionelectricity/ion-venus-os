"""Fixtures: a private D-Bus bus for each test that needs one.

The bus is a dbus-daemon with a configuration of its own, so tests never touch the computer's own buses. Tests that
need D-Bus are skipped where dbus-daemon, dbus-python or PyGObject is missing. On macOS with Homebrew's GLib, PyGObject
finds GLib's libraries only when the tests run with DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator

import pytest

_SEARCH = os.pathsep.join([os.environ.get("PATH", ""), "/usr/bin", "/opt/homebrew/bin"])
DAEMON = shutil.which("dbus-daemon", path=_SEARCH)

_CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:path={socket}</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


def _dbus_problem() -> str | None:
    """Why the D-Bus tests can't run here, or None when they can."""
    if DAEMON is None:
        return "dbus-daemon isn't installed"
    try:
        import dbus.mainloop.glib  # noqa: F401
        import gi

        gi.require_version("GLib", "2.0")
        from gi.repository import GLib  # noqa: F401
    except Exception as exc:  # PyGObject raises an AssertionError when it can't load GLib's libraries
        hint = ""
        if sys.platform == "darwin":
            hint = " (on macOS, run the tests with DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib)"
        error = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        return f"dbus-python or PyGObject can't be used: {error}{hint}"
    return None


DBUS_PROBLEM = _dbus_problem()


@pytest.fixture
def bus_address() -> Iterator[str]:
    """The address of a private bus that lives as long as the test."""
    if DBUS_PROBLEM is not None:
        pytest.skip(DBUS_PROBLEM)
    folder = tempfile.mkdtemp(prefix="ion-bus-")  # a short path: a socket's path has at most 104 bytes on macOS
    socket, config = os.path.join(folder, "bus"), os.path.join(folder, "bus.conf")
    with open(config, "w", encoding="utf-8") as file:
        file.write(_CONFIG.format(socket=socket))
    daemon = subprocess.Popen(
        [DAEMON, f"--config-file={config}", "--nofork", "--print-address=1"], stdout=subprocess.PIPE, text=True
    )
    try:
        address = daemon.stdout.readline().strip()
        if not address:
            pytest.fail("dbus-daemon gave no address")
        yield address
    finally:
        daemon.terminate()
        daemon.wait(10)
        daemon.stdout.close()
        shutil.rmtree(folder, ignore_errors=True)

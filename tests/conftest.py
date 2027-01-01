"""Fixtures: a private D-Bus bus, and the simulated devices from ion-lan-simulator.

The bus is a dbus-daemon with a configuration of its own, so tests never touch the computer's own buses. Tests that
need D-Bus are skipped where dbus-daemon, dbus-python or PyGObject is missing. On macOS with Homebrew's GLib, PyGObject
finds GLib's libraries only when the tests run with DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib.

Tests that need a simulated device run only when ION_LAN_SIMULATOR names simulator/ion_sim.py of ion-lan-simulator,
which a clone of ion-lan-python made with --recurse-submodules has:

    ION_LAN_SIMULATOR=../ion-lan-python/ion-lan-simulator/simulator/ion_sim.py python -m pytest
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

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
        if sys.platform == "darwin" and not isinstance(exc, ImportError):  # installed, but GLib's libraries not found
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


# The simulated devices.

SIMULATOR = os.environ.get("ION_LAN_SIMULATOR")


class Simulator:
    """A simulated device in a process of its own, on a free local port."""

    def __init__(self, *args: str) -> None:
        assert SIMULATOR
        self.process = subprocess.Popen(
            [sys.executable, SIMULATOR, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
        )
        assert self.process.stdout is not None
        self.port = int(json.loads(self.process.stdout.readline())["port"])

    def control(self, actions: dict[str, Any]) -> None:
        """Change the simulated device, through its test interface."""
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/__sim/control", data=json.dumps(actions).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as answer:
            assert answer.status == 200

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=5)
        if self.process.stdout is not None:
            self.process.stdout.close()


def _simulator(*args: str) -> Iterator[Simulator]:
    if not SIMULATOR:
        pytest.skip("ION_LAN_SIMULATOR names no simulator script")
    simulator = Simulator(*args)
    try:
        yield simulator
    finally:
        simulator.stop()


@pytest.fixture
def relay() -> Iterator[Simulator]:
    """A simulated relay that refreshes its readings every 0.2 s, with each channel in a group of its own."""
    yield from _simulator("relay", "--refresh", "0.2")


@pytest.fixture
def grouped_relay() -> Iterator[Simulator]:
    """A simulated relay with channel1 to channel3 in group1 and channel4 in group2 (the simulator's --groups takes
    the group number of each channel, as the relay's own interface numbers them)."""
    yield from _simulator("relay", "--groups", "1,1,1,2", "--refresh", "0.2")


@pytest.fixture
def locked_relay() -> Iterator[Simulator]:
    """A simulated relay that asks for the passcode 12345678."""
    yield from _simulator("relay", "--refresh", "0.2", "--passcode", "12345678")


@pytest.fixture
def hanblue() -> Iterator[Simulator]:
    """A simulated HANblue on a three-phase meter, that reads the meter every second."""
    yield from _simulator("hanblue", "--refresh", "1")


def closed_port() -> int:
    """A local port that nothing listens on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


# Connections to the test bus, and Victron's localsettings on it.

LOCALSETTINGS = Path(__file__).resolve().parent / "localsettings" / "localsettings.py"


def _connection(address: str) -> Any:
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop

    DBusGMainLoop(set_as_default=True)  # every connection on GLib's default main context, which call() runs
    return dbus.bus.BusConnection(address)


@pytest.fixture
def bus(bus_address: str) -> Iterator[Any]:
    """A connection to the test bus, such as the driver's."""
    connection = _connection(bus_address)
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture
def reader(bus_address: str) -> Iterator[Any]:
    """A second connection to the test bus, such as Venus OS's, to read the driver's services with."""
    connection = _connection(bus_address)
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture
def localsettings(bus_address: str, tmp_path: Path) -> Iterator[Path]:
    """Victron's settings service on the test bus, with its settings file in a folder of its own. Yields its log."""
    pytest.importorskip("lxml")
    pytest.importorskip("psutil")
    folder, log = tmp_path / "settings", tmp_path / "localsettings.log"
    folder.mkdir()
    with open(log, "w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, str(LOCALSETTINGS), "--path", str(folder), "--no-delay"],
            env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": bus_address}, stdout=output, stderr=subprocess.STDOUT,
        )
    try:
        yield log
    finally:
        process.terminate()
        process.wait(10)


def log_text(log: Path) -> str:
    return "localsettings said:\n" + log.read_text(encoding="utf-8", errors="replace")[-3000:]


def call(connection: Any, name: str, path: str, method: str, *args: Any, seconds: float = 5) -> Any:
    """Call a com.victronenergy.BusItem method, and run GLib's default main context until the answer comes, so that
    a service in this same process can answer."""
    from gi.repository import GLib

    answers: list[Any] = []
    connection.get_object(name, path).get_dbus_method(method, "com.victronenergy.BusItem")(
        *args, reply_handler=lambda *values: answers.append(values[0] if values else None),
        error_handler=answers.append,
    )
    context = GLib.MainContext.default()
    deadline = time.monotonic() + seconds
    while not answers and time.monotonic() < deadline:
        if not context.iteration(False):
            time.sleep(0.01)
    assert answers, f"{name} {path}: no answer to {method} within {seconds} s"
    if isinstance(answers[0], Exception):
        raise answers[0]
    return answers[0]


@pytest.fixture
def connect(bus_address: str) -> Callable[[], Any]:
    """What a service calls for its own connection, here to the test bus. Each service closes its connection."""
    return lambda: _connection(bus_address)

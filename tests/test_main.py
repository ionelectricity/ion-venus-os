"""The driver as daemontools runs it, python -m ion_venus_os, against the simulated devices on the test bus."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
import types
from pathlib import Path
from typing import Any

import pytest

from ion_venus_os.__main__ import _signal_adder

from .conftest import Simulator
from .test_services import items

ROOT = Path(__file__).resolve().parent.parent
GRID = "com.victronenergy.grid.ion_hanblue_1"
CHANNEL_1, CHANNEL_2 = "com.victronenergy.acload.ion_relay_1_1", "com.victronenergy.acload.ion_relay_1_2"


def wait_for_value(reader: Any, name: str, path: str, driver: subprocess.Popen[bytes], log: Path,
                   timeout: float = 60) -> dict[str, tuple[Any, str]]:
    """Every path of the service `name`, once `path` has a value. It takes about a second; the timeout is for a
    computer under heavy load, where the driver once took over 30 s to start."""
    import dbus

    deadline = time.monotonic() + timeout
    while True:
        try:
            found = items(reader, name)
            if found.get(path, (None, ""))[0] is not None:
                return found
        except dbus.exceptions.DBusException:
            pass  # not on the bus yet
        if time.monotonic() > deadline:
            state = "still running" if driver.poll() is None else f"gone, with exit code {driver.returncode}"
            raise AssertionError(f"{name} {path} has no value after {timeout} s. The driver is {state}, and "
                                 f"said:\n{log.read_text()}")
        time.sleep(0.2)


def read_like_systemcalc(reader: Any, bus_address: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    """velib's DbusMonitor, following grid meters and AC loads the way Venus OS's systemcalc does: it finds the
    services, their device instances and their values with GetItems when it starts."""
    import dbus
    import dbusmonitor

    # DbusMonitor opens a session bus connection of its own and asks for the shared one. Both go to the reader's
    # connection, which the fixture closes before the test bus stops.
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", bus_address)
    monkeypatch.setattr(dbusmonitor, "SessionBus", lambda: reader)
    monkeypatch.setattr(dbus, "SessionBus", lambda: reader)
    options = {"code": None, "whenToLog": "configChange", "accessLevel": None}  # the form systemcalc gives them in
    paths = {path: options for path in ("/Ac/Power", "/Connected", "/CustomName")}
    return dbusmonitor.DbusMonitor({"com.victronenergy.grid": paths, "com.victronenergy.acload": paths})


def test_the_driver_publishes_the_devices(
    bus_address: str, reader: Any, localsettings: Path, relay: Simulator, hanblue: Simulator, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = tmp_path / "config.ini"
    config.write_text(textwrap.dedent(f"""
        [driver]
        relay_interval = 3
        hanblue_interval = 10

        [relay 1]
        name = Workshop
        address = 127.0.0.1
        port = {relay.port}
        https = off
        position = input
        channels = 1 2

        [hanblue 1]
        name = Main meter
        address = 127.0.0.1
        port = {hanblue.port}
        """), encoding="utf-8")
    log = tmp_path / "driver.log"
    path = os.pathsep.join([str(ROOT / "src"), str(ROOT / "ext" / "velib_python")])
    environment = {**os.environ, "DBUS_SESSION_BUS_ADDRESS": bus_address, "PYTHONPATH": path}
    with open(log, "w", encoding="utf-8") as output:
        driver = subprocess.Popen([sys.executable, "-m", "ion_venus_os", str(config)], env=environment,
                                  stdout=output, stderr=subprocess.STDOUT)
    try:
        grid = wait_for_value(reader, GRID, "/Ac/Power", driver, log)
        load = wait_for_value(reader, CHANNEL_2, "/Ac/L1/Power", driver, log)
        assert (grid["/Connected"][0], grid["/CustomName"][0], grid["/DeviceInstance"][0]) == (1, "Main meter", 50)
        assert grid["/Ac/Energy/Forward"][0] > 4000  # kWh
        assert (load["/Connected"][0], load["/CustomName"][0]) == (1, "Workshop, channel 2")
        assert load["/DeviceInstance"][0] == 51  # channel 1 has 50
        assert load["/Ac/L1/Power"][0] < 0  # the simulated inverter on channel 2 exports
        names = [str(name) for name in reader.list_names()]
        assert CHANNEL_1 in names and "com.victronenergy.acload.ion_relay_1_3" not in names  # 3 isn't published

        monitor = read_like_systemcalc(reader, bus_address, monkeypatch)
        assert monitor.get_service_list("com.victronenergy.grid") == {GRID: 50}
        assert monitor.get_service_list("com.victronenergy.acload") == {CHANNEL_1: 50, CHANNEL_2: 51}
        assert monitor.get_value(GRID, "/Connected") == 1 and monitor.get_value(GRID, "/Ac/Power") is not None
        assert monitor.get_value(CHANNEL_2, "/CustomName") == "Workshop, channel 2"
        assert monitor.get_value(CHANNEL_2, "/Ac/Power") < 0
    finally:
        driver.send_signal(signal.SIGTERM)
        code = driver.wait(15)
    said = log.read_text()
    assert code == 0, said
    assert "started for 1 relay and 1 HANblue" in said and said.rstrip().endswith("Stopped"), said
    assert GRID not in [str(name) for name in reader.list_names()]


def fake_gi(monkeypatch: pytest.MonkeyPatch, glib_unix: Any) -> None:
    """A gi package whose GLibUnix is `glib_unix`, or that has no GLibUnix when it is None."""
    def require_version(namespace: str, version: str) -> None:
        if glib_unix is None:
            raise ValueError(f"Namespace {namespace} not available")

    monkeypatch.setitem(sys.modules, "gi", types.SimpleNamespace(require_version=require_version))
    monkeypatch.setitem(sys.modules, "gi.repository", types.SimpleNamespace(GLibUnix=glib_unix))


@pytest.mark.parametrize(
    ("glib_unix", "chosen"),
    [
        (types.SimpleNamespace(signal_add="GLibUnix.signal_add"), "GLibUnix.signal_add"),  # GLib 2.80 or newer
        (types.SimpleNamespace(signal_add_full="GLibUnix.signal_add_full"), "GLib.unix_signal_add"),  # PyGObject 3.48
        (None, "GLib.unix_signal_add"),  # GLib before 2.80
    ],
)
def test_the_signal_handler_finds_its_function(monkeypatch: pytest.MonkeyPatch, glib_unix: Any, chosen: str) -> None:
    fake_gi(monkeypatch, glib_unix)
    assert _signal_adder(types.SimpleNamespace(unix_signal_add="GLib.unix_signal_add")) == chosen

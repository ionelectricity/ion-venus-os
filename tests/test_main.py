"""The driver as daemontools runs it, python -m ion_venus_os, against the simulated devices on the test bus."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from ion_venus_os.__main__ import _signal_adder

from .conftest import Simulator
from .test_services import items

ROOT = Path(__file__).resolve().parent.parent
GRID = "com.victronenergy.grid.ion_hanblue_1"
CHANNEL_1 = "com.victronenergy.acload.ion_relay_1_channel1"
CHANNEL_2 = "com.victronenergy.acload.ion_relay_1_channel2"
GROUP = "com.victronenergy.acload.ion_relay_2_group{}"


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
    services, their device instances and their values with GetItems when it starts, and when a service appears."""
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


def run_until(condition: Callable[[], bool], what: str, log: Path, timeout: float = 60) -> None:
    """Run GLib's default main context, where DbusMonitor learns of services that come and go, until `condition`."""
    from gi.repository import GLib

    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what}: still not so after {timeout} s. The driver said:\n{log.read_text()}")
        if not context.iteration(False):
            time.sleep(0.05)


def test_the_driver_publishes_the_devices(
    bus_address: str, reader: Any, localsettings: Path, relay: Simulator, grouped_relay: Simulator,
    hanblue: Simulator, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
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
        channels = channel1 channel2

        [relay 2]
        name = Heat pump
        address = 127.0.0.1
        port = {grouped_relay.port}
        https = off
        position = output
        phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1
        loads = groups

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
        group = wait_for_value(reader, GROUP.format(1), "/Ac/L3/Power", driver, log)
        wait_for_value(reader, GROUP.format(2), "/Ac/L1/Voltage", driver, log)
        assert (grid["/Connected"][0], grid["/CustomName"][0], grid["/DeviceInstance"][0]) == (1, "Main meter", 50)
        assert grid["/Ac/Energy/Forward"][0] > 4000  # kWh
        assert (load["/Connected"][0], load["/CustomName"][0]) == (1, "Workshop, channel2")
        assert load["/Ac/L1/Power"][0] < 0  # the simulated inverter on channel2 exports
        assert group["/Connected"][0] == 1
        assert group["/CustomName"][0] == "Heat pump, group1: channel1, channel2, channel3"
        assert all(f"/Ac/L{n}/Power" in group for n in (1, 2, 3)) and "/PhaseSetting" not in group  # three-phase
        names = [str(name) for name in reader.list_names()]
        assert CHANNEL_1 in names and "com.victronenergy.acload.ion_relay_1_channel3" not in names  # not published

        monitor = read_like_systemcalc(reader, bus_address, monkeypatch)
        assert monitor.get_service_list("com.victronenergy.grid") == {GRID: 50}
        loads = monitor.get_service_list("com.victronenergy.acload")
        assert set(loads) == {CHANNEL_1, CHANNEL_2, GROUP.format(1), GROUP.format(2)}
        assert sorted(loads.values()) == [50, 51, 52, 53]  # in whichever order the relays answered first
        assert monitor.get_value(GRID, "/Connected") == 1 and monitor.get_value(GRID, "/Ac/Power") is not None
        assert monitor.get_value(CHANNEL_2, "/CustomName") == "Workshop, channel2"
        assert monitor.get_value(CHANNEL_2, "/Ac/Power") < 0
        assert monitor.get_value(GROUP.format(2), "/CustomName") == "Heat pump, group2: channel4"

        grouped_relay.control({"groups": [1, 2, 2, 3]})  # an installer regroups the channels
        run_until(lambda: GROUP.format(3) in monitor.get_service_list("com.victronenergy.acload")
                  and monitor.get_value(GROUP.format(1), "/CustomName") == "Heat pump, group1: channel1"
                  and monitor.get_value(GROUP.format(2), "/CustomName") == "Heat pump, group2: channel2, channel3",
                  "the regrouped loads", log)
        regrouped = monitor.get_service_list("com.victronenergy.acload")
        assert {name: regrouped[name] for name in loads} == loads  # every service kept its device instance
        assert regrouped[GROUP.format(3)] == 54
        assert monitor.get_value(GROUP.format(3), "/CustomName") == "Heat pump, group3: channel4"
    finally:
        driver.send_signal(signal.SIGTERM)
        code = driver.wait(15)
    said = log.read_text()
    assert code == 0, said
    assert "started for 2 relays and 1 HANblue®" in said and said.rstrip().endswith("Stopped"), said
    assert said.count("the relay groups changed") == 1, said
    assert GRID not in [str(name) for name in reader.list_names()]


def test_the_driver_waits_for_a_name_another_program_has(
    bus_address: str, reader: Any, localsettings: Path, relay: Simulator, tmp_path: Path
) -> None:
    """A service that can't get its name is logged once and tried again at each tick. Its connection is closed each
    time, which must not end the driver, as a disconnected bus connection otherwise does."""
    import dbus

    config = tmp_path / "config.ini"
    config.write_text(f"[relay 1]\naddress = 127.0.0.1\nport = {relay.port}\nhttps = off\nposition = input\n"
                      "channels = channel1\n", encoding="utf-8")
    log = tmp_path / "driver.log"
    path = os.pathsep.join([str(ROOT / "src"), str(ROOT / "ext" / "velib_python")])
    environment = {**os.environ, "DBUS_SESSION_BUS_ADDRESS": bus_address, "PYTHONPATH": path}
    holder = dbus.bus.BusConnection(bus_address)
    holder.request_name(CHANNEL_1, dbus.bus.NAME_FLAG_DO_NOT_QUEUE)  # another program has the name
    with open(log, "w", encoding="utf-8") as output:
        driver = subprocess.Popen([sys.executable, "-m", "ion_venus_os", str(config)], env=environment,
                                  stdout=output, stderr=subprocess.STDOUT)
    try:
        run_until(lambda: "can't publish it on D-Bus" in log.read_text() or driver.poll() is not None,
                  "the failure to publish", log)
        time.sleep(3)  # three more ticks, each trying again
        assert driver.poll() is None, log.read_text()
        holder.release_name(CHANNEL_1)
        wait_for_value(reader, CHANNEL_1, "/Ac/L1/Power", driver, log)
    finally:
        holder.close()
        driver.send_signal(signal.SIGTERM)
        code = driver.wait(15)
    said = log.read_text()
    assert code == 0 and said.count("can't publish it on D-Bus") == 1, said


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

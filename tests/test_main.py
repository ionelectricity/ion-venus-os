"""The driver as daemontools runs it, python -m ion_venus_os, against the simulated devices on the test bus."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

from .conftest import Simulator
from .test_services import items

ROOT = Path(__file__).resolve().parent.parent


def wait_for_value(reader: Any, name: str, path: str, log: Path, timeout: float = 30) -> dict[str, tuple[Any, str]]:
    """Every path of the service `name`, once `path` has a value."""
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
            raise AssertionError(f"{name} {path} has no value after {timeout} s. The driver said:\n{log.read_text()}")
        time.sleep(0.2)


def test_the_driver_publishes_the_devices(
    bus_address: str, reader: Any, localsettings: Path, relay: Simulator, hanblue: Simulator, tmp_path: Path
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
        grid = wait_for_value(reader, "com.victronenergy.grid.ion_hanblue_1", "/Ac/Power", log)
        load = wait_for_value(reader, "com.victronenergy.acload.ion_relay_1_2", "/Ac/L1/Power", log)
        assert (grid["/Connected"][0], grid["/CustomName"][0], grid["/DeviceInstance"][0]) == (1, "Main meter", 50)
        assert grid["/Ac/Energy/Forward"][0] > 4000  # kWh
        assert (load["/Connected"][0], load["/CustomName"][0]) == (1, "Workshop, channel 2")
        assert load["/DeviceInstance"][0] == 51  # channel 1 has 50
        assert load["/Ac/L1/Power"][0] < 0  # the simulated inverter on channel 2 exports
        names = [str(name) for name in reader.list_names()]
        assert "com.victronenergy.acload.ion_relay_1_1" in names
        assert "com.victronenergy.acload.ion_relay_1_3" not in names  # channel 3 isn't published
    finally:
        driver.send_signal(signal.SIGTERM)
        code = driver.wait(15)
    said = log.read_text()
    assert code == 0, said
    assert "started for 1 relay and 1 HANblue" in said and said.rstrip().endswith("Stopped"), said
    assert "com.victronenergy.grid.ion_hanblue_1" not in [str(name) for name in reader.list_names()]

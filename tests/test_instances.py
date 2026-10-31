"""Device instances, from Victron's own localsettings on the test bus, as on a GX device."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

LOCALSETTINGS = Path(__file__).resolve().parent / "localsettings" / "localsettings.py"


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


def instance(bus: object, unique: str, wanted: str) -> str:
    """Ask localsettings for a device instance, the way the driver does, through velib's SettingsDevice."""
    from settingsdevice import SettingsDevice

    path = f"/Settings/Devices/{unique}/ClassAndVrmInstance"
    settings = SettingsDevice(bus, {"instance": [path, wanted, 0, 0]}, None, timeout=10)
    return str(settings["instance"])


def test_each_device_gets_an_instance_of_its_own(bus_address: str, localsettings: Path) -> None:
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop

    DBusGMainLoop(set_as_default=True)
    bus = dbus.bus.BusConnection(bus_address)
    try:
        first = instance(bus, "ion_hanblue_aabbccddeeff", "grid:40")
        second = instance(bus, "ion_hanblue_112233445566", "grid:40")  # wants the same one
        again = instance(bus, "ion_hanblue_aabbccddeeff", "grid:40")  # after a restart: the one it had
        load = instance(bus, "ion_relay_SIM00001_1", "acload:40")  # another class: instance 40 is free there
    finally:
        bus.close()
    assert (first, second, again, load) == ("grid:40", "grid:41", "grid:40", "acload:40"), log_text(localsettings)


def log_text(log: Path) -> str:
    return "localsettings said:\n" + log.read_text(encoding="utf-8", errors="replace")[-3000:]

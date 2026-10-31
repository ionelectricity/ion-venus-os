"""The D-Bus services, read back over the test bus, with Victron's localsettings handing out the device instances."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ion_lan import HANblueInfo, RelayInfo, RelayVariant

from ion_venus_os.config import HANblueConfig, RelayConfig
from ion_venus_os.paths import channel_values, grid_values

from .conftest import call
from .samples import NOW, four_channel_reading, meter_reading, three_phase_reading


def items(reader: Any, name: str) -> dict[str, tuple[Any, str]]:
    """Every path of a service with its value and text, as Venus OS reads them with GetItems."""
    from ve_utils import unwrap_dbus_value

    found = call(reader, name, "/", "GetItems")
    return {str(path): (unwrap_dbus_value(item["Value"]), str(item["Text"])) for path, item in found.items()}


def relay_info(variant: RelayVariant = RelayVariant.FOUR_SINGLE_PHASE) -> RelayInfo:
    return RelayInfo(serial_number="SIM00001", variant=variant, firmware_version="1.4.2", interfaces=("ethernet",),
                     passcode_required=False, clock=NOW)


def test_a_hanblue_as_the_grid_meter(connect: Callable[[], Any], reader: Any, localsettings: Path) -> None:
    from ion_venus_os.services import PREFERRED_INSTANCE, grid_service

    settings = HANblueConfig(index=1, address="192.168.1.60", name="Main meter")
    info = HANblueInfo(device_id="AA:BB:CC:DD:EE:FF", cloud_connected=True, read_interval=60.0)
    service = grid_service(settings, info, None, (1, 2, 3), connect=connect)
    try:
        assert service.name == "com.victronenergy.grid.ion_hanblue_1"
        found = items(reader, service.name)
        assert found["/ProductName"] == ("iON HANblue", "iON HANblue")
        assert found["/ProductId"] == (0xFFFF, "0xFFFF")
        assert found["/DeviceInstance"][0] == service.instance == PREFERRED_INSTANCE
        assert (found["/CustomName"][0], found["/Serial"][0]) == ("Main meter", "AA:BB:CC:DD:EE:FF")
        assert (found["/Mgmt/ProcessName"][0], found["/Mgmt/Connection"][0]) == ("ion-venus-os", "LAN 192.168.1.60")
        assert found["/FirmwareVersion"][0] is None  # the HANblue doesn't report one
        assert found["/Connected"][0] == 0 and found["/Ac/Power"] == (None, "---")  # no reading yet
        assert "/Ac/L3/Voltage" in found

        service.update(grid_values(meter_reading(), (1, 2, 3)), connected=True)
        found = items(reader, service.name)
        assert found["/Connected"][0] == 1
        assert found["/Ac/Power"] == (3010.0, "3010 W")
        assert found["/Ac/Energy/Forward"] == (4339.0, "4339.00 kWh")
        assert found["/Ac/L2/Current"] == (None, "---")  # the meter doesn't report it
    finally:
        service.close()


def test_a_four_channel_relay_as_ac_loads(connect: Callable[[], Any], reader: Any, localsettings: Path) -> None:
    from ion_venus_os.services import PREFERRED_INSTANCE, load_services

    settings = RelayConfig(index=1, address="192.168.1.50", position=1, name="Workshop", phases=(1, 2, 3, 1),
                           channels=(1, 3))
    services = load_services(settings, relay_info(), four_channel_reading(), connect=connect)
    try:
        assert [s.name for s in services] == [
            "com.victronenergy.acload.ion_relay_1_1", "com.victronenergy.acload.ion_relay_1_3"
        ]
        assert [s.instance for s in services] == [PREFERRED_INSTANCE, PREFERRED_INSTANCE + 1]
        third = items(reader, services[1].name)
        assert third["/CustomName"][0] == "Workshop, channel 3"
        assert (third["/Position"][0], third["/PhaseSetting"][0], third["/IsGenericEnergyMeter"][0]) == (1, 3, 1)
        assert (third["/Serial"][0], third["/FirmwareVersion"][0]) == ("SIM00001", "1.4.2")
        assert third["/Ac/L3/Power"] == (0.0, "0 W") and "/Ac/L1/Power" not in third  # channel 3 is on L3, and off

        services[1].update(channel_values(None, 3, 3), connected=False)  # the relay stopped answering
        third = items(reader, services[1].name)
        assert third["/Connected"][0] == 0 and third["/Ac/L3/Voltage"] == (None, "---")
    finally:
        for service in services:
            service.close()


def test_a_three_phase_relay_as_one_ac_load(connect: Callable[[], Any], reader: Any, localsettings: Path) -> None:
    from ion_venus_os.services import load_services

    settings = RelayConfig(index=2, address="192.168.1.51", position=0)
    services = load_services(settings, relay_info(RelayVariant.THREE_PHASE), three_phase_reading(), connect=connect)
    try:
        assert [s.name for s in services] == ["com.victronenergy.acload.ion_relay_2"]
        found = items(reader, services[0].name)
        assert (found["/CustomName"][0], found["/Position"][0]) == ("iON Smart Relay 2", 0)
        assert "/PhaseSetting" not in found
        assert found["/Ac/Power"] == (1500.0, "1500 W")
        assert [found[f"/Ac/L{n}/Power"][0] for n in (1, 2, 3)] == [1000.0, 500.0, 0.0]
    finally:
        services[0].close()

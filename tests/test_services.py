"""The D-Bus services, read back over the test bus, with Victron's localsettings handing out the device instances."""

from __future__ import annotations

import gc
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from ion_lan import Channel, Group, HANblueInfo, RelayInfo

from ion_venus_os.config import HANblueConfig, RelayConfig
from ion_venus_os.paths import channel_values, grid_values, group_values

from .conftest import call
from .samples import NOW, four_channel_reading, meter_reading, three_phase_reading

PHASES = {"channel1": 1, "channel2": 2, "channel3": 3, "channel4": 1}  # L1, L2, L3 and L1
THREE = (Channel.CHANNEL1, Channel.CHANNEL2, Channel.CHANNEL3)


def items(reader: Any, name: str) -> dict[str, tuple[Any, str]]:
    """Every path of a service with its value and text, as Venus OS reads them with GetItems."""
    from ve_utils import unwrap_dbus_value

    found = call(reader, name, "/", "GetItems")
    return {str(path): (unwrap_dbus_value(item["Value"]), str(item["Text"])) for path, item in found.items()}


def relay_info(firmware: str = "2.3.0") -> RelayInfo:
    return RelayInfo(serial_number="SIM00001", firmware_version=firmware, controller_version="1.4.2",
                     interfaces=("ethernet",), passcode_required=False, clock=NOW)


def phases_present(found: dict[str, Any]) -> list[str]:
    return sorted({path.split("/")[2] for path in found if path.startswith("/Ac/L")})


def test_a_hanblue_as_the_grid_meter(connect: Callable[[], Any], reader: Any, localsettings: Path) -> None:
    from ion_venus_os.services import PREFERRED_INSTANCE, grid_service

    settings = HANblueConfig(index=1, address="192.168.1.60", name="Main meter")
    info = HANblueInfo(device_id="AA:BB:CC:DD:EE:FF", cloud_connected=True, read_interval=60.0)
    service = grid_service(settings, info, None, (1, 2, 3), connect=connect)
    try:
        assert service.name == "com.victronenergy.grid.ion_hanblue_1"
        found = items(reader, service.name)
        assert found["/ProductName"] == ("HANblue®", "HANblue®")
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


def test_a_relay_as_an_ac_load_for_each_channel(connect: Callable[[], Any], reader: Any, localsettings: Path) -> None:
    from ion_venus_os.services import PREFERRED_INSTANCE, channel_loads

    settings = RelayConfig(index=1, address="192.168.1.50", position=1, name="Workshop", phases=PHASES,
                           channels=("channel1", "channel3"))
    services = channel_loads(settings, relay_info(), four_channel_reading(), connect=connect)
    try:
        assert [s.name for s in services] == [
            "com.victronenergy.acload.ion_relay_1_channel1", "com.victronenergy.acload.ion_relay_1_channel3"
        ]
        assert [s.instance for s in services] == [PREFERRED_INSTANCE, PREFERRED_INSTANCE + 1]
        third = items(reader, services[1].name)
        assert third["/CustomName"][0] == "Workshop, channel3"
        assert third["/ProductName"][0] == "iON 4-Circuit Smart Relay"
        assert (third["/Position"][0], third["/PhaseSetting"][0], third["/IsGenericEnergyMeter"][0]) == (1, 3, 1)
        assert (third["/Serial"][0], third["/FirmwareVersion"][0]) == ("SIM00001", "2.3.0")
        assert third["/Ac/L3/Power"] == (0.0, "0 W") and phases_present(third) == ["L3"]  # channel3 is off

        services[1].update(channel_values(None, Channel.CHANNEL3, 3), connected=False)  # the relay stopped answering
        third = items(reader, services[1].name)
        assert third["/Connected"][0] == 0 and third["/Ac/L3/Voltage"] == (None, "---")
    finally:
        for service in services:
            service.close()


def test_a_group_on_three_phases_as_one_three_phase_load(
    connect: Callable[[], Any], reader: Any, localsettings: Path
) -> None:
    from ion_venus_os.services import PREFERRED_INSTANCE, group_load

    settings = RelayConfig(index=2, address="192.168.1.51", position=0, phases=PHASES, loads="groups")
    service = group_load(settings, relay_info(), Group.GROUP1, THREE, three_phase_reading(), connect=connect)
    try:
        assert (service.name, service.instance) == ("com.victronenergy.acload.ion_relay_2_group1", PREFERRED_INSTANCE)
        found = items(reader, service.name)
        assert found["/CustomName"][0] == "iON Circuits 2, group1: channel1, channel2, channel3"
        assert found["/Position"][0] == 0
        assert "/PhaseSetting" not in found and found["/IsGenericEnergyMeter"][0] == 1
        assert found["/Ac/Power"] == (1500.0, "1500 W") and found["/Ac/PowerFactor"][1] == "0.833"
        assert [found[f"/Ac/L{n}/Power"][0] for n in (1, 2, 3)] == [1000.0, 500.0, 0.0]
        assert phases_present(found) == ["L1", "L2", "L3"]

        stale = four_channel_reading(stale=True, groups=("group1", "group1", "group1", "group2"))
        service.update(group_values(stale, THREE, settings.phases), connected=True)
        found = items(reader, service.name)
        assert found["/Connected"][0] == 1 and found["/Ac/Power"] == (None, "---")  # answers, but stale
        assert found["/Ac/L2/Voltage"] == (None, "---")
    finally:
        service.close()


def test_a_group_on_one_phase_has_its_phase(connect: Callable[[], Any], reader: Any, localsettings: Path) -> None:
    from ion_venus_os.services import PREFERRED_INSTANCE, group_load

    settings = RelayConfig(index=2, address="192.168.1.51", position=1, name="Kitchen",
                           phases={**PHASES, "channel3": 2}, loads="groups")
    reading = four_channel_reading(groups=("group1", "group2", "group2", "group3"))
    second = group_load(settings, relay_info(firmware=""), Group.GROUP2, (Channel.CHANNEL2, Channel.CHANNEL3),
                        reading, connect=connect)
    third = group_load(settings, relay_info(firmware=""), Group.GROUP3, (Channel.CHANNEL4,), reading, connect=connect)
    try:
        assert [second.instance, third.instance] == [PREFERRED_INSTANCE, PREFERRED_INSTANCE + 1]
        assert (second.name, third.name) == ("com.victronenergy.acload.ion_relay_2_group2",
                                             "com.victronenergy.acload.ion_relay_2_group3")
        found = items(reader, second.name)
        assert (found["/CustomName"][0], found["/PhaseSetting"][0]) == ("Kitchen, group2: channel2, channel3", 2)
        assert found["/FirmwareVersion"][0] is None  # the relay didn't say
        assert found["/Ac/L2/Power"] == (-812.0, "-812 W") and phases_present(found) == ["L2"]
        found = items(reader, third.name)
        assert (found["/CustomName"][0], found["/PhaseSetting"][0]) == ("Kitchen, group3: channel4", 1)

        second.update(group_values(None, (Channel.CHANNEL2, Channel.CHANNEL3), settings.phases), connected=False)
        found = items(reader, second.name)
        assert found["/Connected"][0] == 0 and found["/Ac/L2/Current"] == (None, "---")
    finally:
        second.close()
        third.close()


def test_a_service_that_cant_get_its_name_leaves_nothing_behind(
    connect: Callable[[], Any], reader: Any, bus: Any, localsettings: Path
) -> None:
    """The driver tries again at each tick while another program has the name, so a failed try must free all it made:
    the service's exported paths would otherwise keep it and its connection alive."""
    import dbus
    from vedbus import VeDbusService

    from ion_venus_os.services import group_load

    settings = RelayConfig(index=4, address="192.168.1.53", position=1, loads="groups")
    name = "com.victronenergy.acload.ion_relay_4_group1"
    bus.request_name(name, dbus.bus.NAME_FLAG_DO_NOT_QUEUE)  # another program has the name
    for _ in range(5):
        with pytest.raises(dbus.exceptions.NameExistsException):
            group_load(settings, relay_info(), Group.GROUP1, THREE, None, connect=connect)
    gc.collect()
    assert [o for o in gc.get_objects() if isinstance(o, VeDbusService) and o.name == name] == []


def test_channel_loads_are_made_all_or_none(
    connect: Callable[[], Any], reader: Any, bus: Any, localsettings: Path
) -> None:
    """When one channel's load can't be made, those made before it go too: left on D-Bus, they would hold their
    names, and every later try would fail on them."""
    import dbus

    from ion_venus_os.services import channel_loads

    settings = RelayConfig(index=5, address="192.168.1.54", position=1, channels=("channel1", "channel2"))
    names = ["com.victronenergy.acload.ion_relay_5_channel1", "com.victronenergy.acload.ion_relay_5_channel2"]
    bus.request_name(names[1], dbus.bus.NAME_FLAG_DO_NOT_QUEUE)
    with pytest.raises(dbus.exceptions.NameExistsException):
        channel_loads(settings, relay_info(), None, connect=connect)
    assert names[0] not in [str(name) for name in reader.list_names()]
    bus.release_name(names[1])
    services = channel_loads(settings, relay_info(), None, connect=connect)
    try:
        assert [service.name for service in services] == names
    finally:
        for service in services:
            service.close()


def test_a_group_made_again_keeps_its_device_instance(
    connect: Callable[[], Any], reader: Any, localsettings: Path
) -> None:
    """After a regroup the driver makes a group's service again, under the same name, with other channels."""
    from ion_venus_os.services import PREFERRED_INSTANCE, group_load

    settings = RelayConfig(index=3, address="192.168.1.52", position=1, loads="groups")
    first = group_load(settings, relay_info(), Group.GROUP1, THREE, None, connect=connect)
    services = [group_load(settings, relay_info(), Group.GROUP2, (Channel.CHANNEL4,), None, connect=connect)]
    try:
        first.close()
        services.append(group_load(settings, relay_info(), Group.GROUP1, (Channel.CHANNEL1,), None, connect=connect))
        other, again = services
        n = PREFERRED_INSTANCE
        assert (first.instance, other.instance, again.instance) == (n, n + 1, n)
        found = items(reader, again.name)
        assert found["/CustomName"][0] == "iON Circuits 3, group1: channel1"
        assert phases_present(found) == ["L1"] and found["/PhaseSetting"][0] == 1
    finally:
        for service in services:
            service.close()

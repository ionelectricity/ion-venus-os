"""The D-Bus services the driver publishes, one for each thing Venus OS shows.

A HANblue® is a grid meter, com.victronenergy.grid.ion_hanblue_<N>. A relay is AC loads: with loads = channels, one for
each channel it publishes, such as com.victronenergy.acload.ion_relay_<N>_channel2; with loads = groups, one for each
relay group, such as com.victronenergy.acload.ion_relay_<N>_group1. N is the number in the device's section of the
configuration; channels and groups are named by id, never numbered (ion-lan#7).

Each service is a VeDbusService from Victron's velib_python, on a D-Bus connection of its own: a connection can export
only one object at each path, and every service has "/". The driver makes a service once it knows who the device is,
because the device's serial number or device ID keys its device instance in Venus OS's settings. The service gets
all its paths then, and afterwards only their values change; when a relay group's channels change, the driver makes
the group's service again.
"""

from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Callable
from typing import Any

import dbus
from ion_lan import Channel, Group, HANblueInfo, MeterReading, RelayInfo, RelayReading
from settingsdevice import SettingsDevice
from vedbus import VeDbusService

from . import __version__
from .config import HANblueConfig, RelayConfig
from .paths import Values, channel_values, grid_values, group_values, text

PRODUCT_ID = 0xFFFF  # Victron's product list has no iON products
RELAY_PRODUCT = "iON 4-Circuit Smart Relay"  # the full name of iON Circuits
HANBLUE_PRODUCT = "HANblue®"
PREFERRED_INSTANCE = 50  # localsettings gives the next free instance when another device of the class has this one
SETTINGS_TIMEOUT = 120  # seconds to wait for localsettings, which can start after the driver when the GX device boots


def new_connection() -> Any:
    """A private connection to Venus OS's system bus, or to the session bus when DBUS_SESSION_BUS_ADDRESS names one,
    as velib and localsettings choose."""
    if "DBUS_SESSION_BUS_ADDRESS" in os.environ:
        return dbus.SessionBus(private=True)
    return dbus.SystemBus(private=True)


class Service:
    """One VeDbusService: the mandatory paths, a few fixed ones, and the measurements."""

    def __init__(self, *, name: str, device_class: str, unique: str, product: str, address: str, custom_name: str,
                 serial: str, firmware: str | None, values: Values, fixed: dict[str, Any] | None = None,
                 connect: Callable[[], Any] = new_connection) -> None:
        self.name = name
        self._bus = connect()
        service = None
        try:
            self.instance = device_instance(self._bus, unique, device_class)
            service = VeDbusService(name, bus=self._bus, register=False)
            service.add_mandatory_paths(
                processname="ion-venus-os", processversion=__version__, connection=f"LAN {address}",
                deviceinstance=self.instance, productid=PRODUCT_ID, productname=product, firmwareversion=firmware,
                hardwareversion=None, connected=0,
            )
            service.add_path("/Serial", serial)
            service.add_path("/CustomName", custom_name)
            for path, value in (fixed or {}).items():
                service.add_path(path, value)
            for path, value in values.items():
                service.add_path(path, value, gettextcallback=text)
            self._paths = tuple(values)
            self._service = service
            service.register()  # raises when another program has the name
        except BaseException:
            try:
                if service is not None:  # its exported paths would keep it and its connection alive for good
                    service.__del__()
            finally:
                _close(self._bus)  # the service's own connection, which nothing else will close
            raise

    def update(self, values: Values, connected: bool) -> None:
        """Set the measurements, and whether the device answers, in one ItemsChanged signal."""
        new = tuple(path for path in values if path not in self._paths)
        for path in new:  # a phase the meter reports for the first time
            self._service.add_path(path, None, gettextcallback=text)
        self._paths += new
        with self._service as changes:
            changes["/Connected"] = 1 if connected else 0
            for path in self._paths:
                changes[path] = values.get(path)

    def close(self) -> None:
        """Take the service off D-Bus now, rather than whenever Python collects it, as vedbus.py describes."""
        try:
            self._service.__del__()
        finally:
            _close(self._bus)  # which also gives up the name, should unexporting have failed


def _close(bus: Any) -> None:
    """Close a service's connection without ending the driver. libdbus ends the process when a connection that
    dbus.SystemBus or dbus.SessionBus opened is disconnected, and closing it counts once GLib's main loop sees it:
    velib's settings items keep the connection object alive for that. Without this, the driver would exit with
    status 1 when a regroup takes a group's service off D-Bus, or when another program has a service's name."""
    bus.set_exit_on_disconnect(False)
    bus.close()


def device_instance(bus: Any, unique: str, device_class: str) -> int:
    """The device instance that localsettings keeps for `unique`: the one the device had, or else a free one."""
    path = f"/Settings/Devices/{unique}/ClassAndVrmInstance"
    wanted = f"{device_class}:{PREFERRED_INSTANCE}"
    settings = SettingsDevice(bus, {"instance": [path, wanted, 0, 0]}, None, timeout=SETTINGS_TIMEOUT)
    return int(str(settings["instance"]).rsplit(":", 1)[1])


def grid_service(settings: HANblueConfig, info: HANblueInfo, reading: MeterReading | None, phases: tuple[int, ...],
                 connect: Callable[[], Any] = new_connection) -> Service:
    """A HANblue®, as the grid meter."""
    return Service(
        name=f"com.victronenergy.grid.ion_hanblue_{settings.index}", device_class="grid",
        unique=f"ion_hanblue_{_identifier(info.device_id)}", product=HANBLUE_PRODUCT, address=settings.address,
        custom_name=settings.name or "", serial=info.device_id, firmware=None, values=grid_values(reading, phases),
        connect=connect,
    )


def channel_loads(settings: RelayConfig, info: RelayInfo, reading: RelayReading | None,
                  connect: Callable[[], Any] = new_connection) -> list[Service]:
    """A relay with loads = channels: an AC load for each channel it publishes, on that channel's phase. They are made
    together: when one can't be, those made already are closed, since they would keep their names and block the next
    try."""
    name, unique, title, common = _relay(settings, info, connect)
    made: list[Service] = []
    try:
        for channel in settings.channels:
            made.append(Service(
                name=f"{name}_{channel}", unique=f"{unique}_{channel}", custom_name=f"{title}, {channel}",
                values=channel_values(reading, channel, settings.phases[channel]),
                fixed=_load_paths(settings, (channel,)), **common,
            ))
    except BaseException:
        for service in made:
            with contextlib.suppress(Exception):
                service.close()
        raise
    return made


def group_load(settings: RelayConfig, info: RelayInfo, group: Group, channels: tuple[Channel, ...],
               reading: RelayReading | None, connect: Callable[[], Any] = new_connection) -> Service:
    """One relay group of a relay with loads = groups, as an AC load with all of the group's `channels`. Its device
    instance is kept for the relay's serial number and the group's id, whatever channels the group has."""
    name, unique, title, common = _relay(settings, info, connect)
    return Service(
        name=f"{name}_{group}", unique=f"{unique}_{group}", custom_name=f"{title}, {group}: {channel_list(channels)}",
        values=group_values(reading, channels, settings.phases), fixed=_load_paths(settings, channels), **common,
    )


def channel_list(channels: tuple[Channel, ...]) -> str:
    """ "channel4" or "channel1, channel2, channel3" """
    return ", ".join(channels)


def _relay(settings: RelayConfig, info: RelayInfo, connect: Callable[[], Any]) -> tuple[str, str, str, dict[str, Any]]:
    """What a relay's AC loads share: the start of their service names and of their settings keys, the relay's
    name, and the arguments of Service that are the same for each of them."""
    common: dict[str, Any] = {
        "device_class": "acload", "product": RELAY_PRODUCT, "address": settings.address,
        "serial": info.serial_number, "firmware": info.firmware_version or None, "connect": connect,
    }
    return (f"com.victronenergy.acload.ion_relay_{settings.index}", f"ion_relay_{_identifier(info.serial_number)}",
            settings.name or f"iON Circuits {settings.index}", common)


def _load_paths(settings: RelayConfig, channels: tuple[Channel, ...]) -> dict[str, Any]:
    """The fixed paths of a load on `channels`. /PhaseSetting, the phase a single-phase load is on, only for a load
    whose channels are all on one phase. /IsGenericEnergyMeter: an energy meter measures the load, rather than the
    load reporting itself."""
    fixed: dict[str, Any] = {"/Position": settings.position, "/IsGenericEnergyMeter": 1}
    phases = {settings.phases[channel] for channel in channels}
    if len(phases) == 1:
        fixed["/PhaseSetting"] = phases.pop()
    return fixed


def _identifier(text: str) -> str:
    """A device's serial number or device ID as part of a settings path, whose parts are XML names."""
    return re.sub(r"[^A-Za-z0-9_]", "_", text) or "unknown"

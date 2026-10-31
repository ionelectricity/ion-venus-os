"""The D-Bus services the driver publishes, one for each thing Venus OS shows.

A HANblue is a grid meter, com.victronenergy.grid.ion_hanblue_<N>. A relay with four single-phase channels is one AC
load for each channel it publishes, com.victronenergy.acload.ion_relay_<N>_<channel>, and a three-phase relay is one
AC load on three phases, com.victronenergy.acload.ion_relay_<N>. N is the number in the device's section of the
configuration.

Each service is a VeDbusService from Victron's velib_python, on a D-Bus connection of its own: a connection can export
only one object at each path, and every service has "/". The driver makes a service once it knows who the device is,
because the device's serial number or device ID keys its device instance in Venus OS's settings. The service gets
all its paths then, and afterwards only their values change.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from typing import Any

import dbus
from ion_lan import HANblueInfo, MeterReading, RelayInfo, RelayReading, RelayVariant
from settingsdevice import SettingsDevice
from vedbus import VeDbusService

from . import __version__
from .config import HANblueConfig, RelayConfig
from .paths import Values, channel_values, grid_values, text, three_phase_values

PRODUCT_ID = 0xFFFF  # Victron's product list has no iON products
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
            self._bus.close()  # the service's own connection, which nothing else will close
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
        self._service.__del__()
        self._bus.close()


def device_instance(bus: Any, unique: str, device_class: str) -> int:
    """The device instance that localsettings keeps for `unique`: the one the device had, or else a free one."""
    path = f"/Settings/Devices/{unique}/ClassAndVrmInstance"
    wanted = f"{device_class}:{PREFERRED_INSTANCE}"
    settings = SettingsDevice(bus, {"instance": [path, wanted, 0, 0]}, None, timeout=SETTINGS_TIMEOUT)
    return int(str(settings["instance"]).rsplit(":", 1)[1])


def grid_service(settings: HANblueConfig, info: HANblueInfo, reading: MeterReading | None, phases: tuple[int, ...],
                 connect: Callable[[], Any] = new_connection) -> Service:
    """A HANblue, as the grid meter."""
    return Service(
        name=f"com.victronenergy.grid.ion_hanblue_{settings.index}", device_class="grid",
        unique=f"ion_hanblue_{_identifier(info.device_id)}", product="iON HANblue", address=settings.address,
        custom_name=settings.name or "", serial=info.device_id, firmware=None, values=grid_values(reading, phases),
        connect=connect,
    )


def load_services(settings: RelayConfig, info: RelayInfo, reading: RelayReading | None,
                  connect: Callable[[], Any] = new_connection) -> list[Service]:
    """A relay, as AC loads: one for each channel it publishes, or one for a three-phase relay."""
    name = f"com.victronenergy.acload.ion_relay_{settings.index}"
    unique = f"ion_relay_{_identifier(info.serial_number)}"
    title = settings.name or f"iON Smart Relay {settings.index}"
    common: dict[str, Any] = {
        "device_class": "acload", "product": "iON Smart Relay", "address": settings.address,
        "serial": info.serial_number, "firmware": info.firmware_version, "connect": connect,
    }
    # /IsGenericEnergyMeter: an energy meter measures the load, rather than the load reporting itself.
    fixed: dict[str, Any] = {"/Position": settings.position, "/IsGenericEnergyMeter": 1}
    if info.variant is RelayVariant.THREE_PHASE:
        return [Service(name=name, unique=unique, custom_name=title, values=three_phase_values(reading), fixed=fixed,
                        **common)]
    return [
        Service(
            name=f"{name}_{channel}", unique=f"{unique}_{channel}", custom_name=f"{title}, channel {channel}",
            values=channel_values(reading, channel, settings.phases[channel - 1]),
            fixed={**fixed, "/PhaseSetting": settings.phases[channel - 1]}, **common,
        )
        for channel in settings.channels
    ]


def _identifier(text: str) -> str:
    """A device's serial number or device ID as part of a settings path, whose parts are XML names."""
    return re.sub(r"[^A-Za-z0-9_]", "_", text) or "unknown"

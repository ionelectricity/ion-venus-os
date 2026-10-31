"""The test bus itself: a service published with velib_python answers on it, as the driver's services will."""

from __future__ import annotations

import time
from typing import Any

NAME = "com.victronenergy.grid.ion_test"
BUSITEM = "com.victronenergy.BusItem"


def _wait(replies: list[Any], seconds: float = 5) -> None:
    """Run GLib's default main context, which serves both the service and the reader, until a reply arrives."""
    from gi.repository import GLib

    context = GLib.MainContext.default()
    deadline = time.monotonic() + seconds
    while not replies and time.monotonic() < deadline:
        if not context.iteration(False):
            time.sleep(0.01)
    assert replies, f"no reply within {seconds} s"


def test_a_velib_service_answers_on_the_private_bus(bus_address: str) -> None:
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from ve_utils import unwrap_dbus_value
    from vedbus import VeDbusService

    DBusGMainLoop(set_as_default=True)
    service_bus, reader_bus = dbus.bus.BusConnection(bus_address), dbus.bus.BusConnection(bus_address)
    service = VeDbusService(NAME, bus=service_bus, register=False)
    try:
        service.add_path("/Ac/Power", 1500.0, gettextcallback=lambda path, value: f"{value:.0f} W")
        service.add_path("/Ac/L1/Voltage", None)
        service.register()

        replies: list[Any] = []
        reader_bus.get_object(NAME, "/").GetItems(
            dbus_interface=BUSITEM, reply_handler=replies.append, error_handler=replies.append
        )
        _wait(replies)
        assert not isinstance(replies[0], Exception), replies[0]
        items = {str(path): (unwrap_dbus_value(item["Value"]), str(item["Text"])) for path, item in replies[0].items()}
        assert items == {"/Ac/Power": (1500.0, "1500 W"), "/Ac/L1/Voltage": (None, "---")}
    finally:
        service.__del__()  # releases the name and the paths now, as vedbus.py describes, before the bus closes
        reader_bus.close()
        service_bus.close()

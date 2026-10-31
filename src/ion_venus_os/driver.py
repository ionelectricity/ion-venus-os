"""Keeping Venus OS's D-Bus services in step with what the reader last read.

The main thread, which runs GLib's main loop and answers D-Bus, calls tick() every second. A device's services are made
at the first tick after the reader learns who the device is (a HANblue also needs a reading, for its phases); after
that, each tick copies the newest values into them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from ion_lan import RelayVariant

from .config import Config, HANblueConfig, RelayConfig
from .paths import channel_values, grid_values, three_phase_values
from .reader import Reader
from .services import Service, grid_service, load_services, new_connection

_LOGGER = logging.getLogger(__name__)


class Driver:
    """The reader and the D-Bus services of every configured device."""

    def __init__(self, config: Config, connect: Callable[[], Any] = new_connection) -> None:
        self.config = config
        self.reader = Reader(config)
        self._connect = connect
        self._relays: dict[int, tuple[RelayVariant, list[Service]]] = {}
        self._meters: dict[int, Service] = {}
        self._failed: dict[int | str, str] = {}  # the last error in making a device's services, to log it once

    def start(self) -> None:
        self.reader.start()

    def stop(self) -> None:
        """Stop reading, and take every service off D-Bus."""
        self.reader.stop()
        services = [s for _, relay in self._relays.values() for s in relay] + list(self._meters.values())
        for service in services:
            service.close()
        self._relays.clear()
        self._meters.clear()

    def tick(self) -> bool:
        """Copy the newest readings into the services. Returns True, so that GLib calls it again."""
        try:
            snapshot = self.reader.snapshot()
            for relay in self.config.relays:
                self._update_relay(relay, snapshot.relays[relay.index])
            for hanblue in self.config.hanblues:
                self._update_meter(hanblue, snapshot.meters[hanblue.index])
        except Exception:  # a bug: log it, and carry on at the next tick rather than stop updating for good
            _LOGGER.exception("Updating the D-Bus services failed")
        return True

    def _update_relay(self, settings: RelayConfig, state: Any) -> None:
        known = self._relays.get(settings.index)
        if known is None:
            if state.info is None:
                return  # not reached yet
            services = self._make(settings.index, f"Relay {settings.index} at {settings.address}",
                                  lambda: load_services(settings, state.info, state.reading, connect=self._connect))
            if services is None:
                return
            known = self._relays[settings.index] = (state.info.variant, services)
        variant, services = known
        connected = bool(state.reachable)
        if variant is RelayVariant.THREE_PHASE:
            services[0].update(three_phase_values(state.reading), connected)
            return
        for service, channel in zip(services, settings.channels):
            service.update(channel_values(state.reading, channel, settings.phases[channel - 1]), connected)

    def _update_meter(self, settings: HANblueConfig, state: Any) -> None:
        service = self._meters.get(settings.index)
        if service is None:
            if state.info is None or not state.phases:
                return  # not reached yet, or no meter reading yet
            service = self._make(f"hanblue {settings.index}", f"HANblue {settings.index} at {settings.address}",
                                 lambda: grid_service(settings, state.info, state.reading, state.phases,
                                                      connect=self._connect))
            if service is None:
                return
            self._meters[settings.index] = service
        service.update(grid_values(state.reading, state.phases), bool(state.reachable))

    def _make(self, key: int | str, label: str, make: Callable[[], Any]) -> Any:
        """Make a device's services, logging each failure once and then trying again at each tick."""
        try:
            made = make()
        except Exception as exc:  # localsettings isn't there, or another program has the service's name
            if self._failed.get(key) != str(exc):
                self._failed[key] = str(exc)
                _LOGGER.error("%s: can't publish it on D-Bus: %s", label, exc)
            return None
        self._failed.pop(key, None)
        for service in made if isinstance(made, list) else [made]:
            _LOGGER.info("%s: published as %s, device instance %d", label, service.name, service.instance)
        return made

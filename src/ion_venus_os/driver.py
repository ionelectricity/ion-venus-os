"""Keeping Venus OS's D-Bus services in step with what the reader last read.

The main thread, which runs GLib's main loop and answers D-Bus, calls tick() every second. A device's services are made
at the first tick after the reader learns who the device is. A HANblue also needs a reading, for its phases, and so
does a relay with loads = groups, for its relay groups. After that, each tick copies the newest values into them.

With loads = groups, each tick also follows the relay's groups, which an installer can change while the driver runs:
a new group gets a service, the service of a group that is gone leaves D-Bus, and a group whose channels changed gets
its service made again, since its paths and its name change with them. Each group keeps its device instance.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Hashable
from functools import partial
from typing import Any

from ion_lan import Channel, Group, RelayInfo, RelayReading

from .config import Config, HANblueConfig, RelayConfig
from .paths import Groups, channel_values, grid_values, group_channels, group_values
from .reader import Reader
from .services import Service, channel_list, channel_loads, grid_service, group_load, new_connection

_LOGGER = logging.getLogger(__name__)


class Driver:
    """The reader and the D-Bus services of every configured device."""

    def __init__(self, config: Config, connect: Callable[[], Any] = new_connection) -> None:
        self.config = config
        self.reader = Reader(config)
        self._connect = connect
        self._channels: dict[int, list[Service]] = {}  # loads = channels: each relay's loads, in channel order
        self._groups: dict[int, dict[Group, tuple[tuple[Channel, ...], Service]]] = {}  # loads = groups: by group
        self._layouts: dict[int, Groups] = {}  # loads = groups: the groups each relay had at the last reading
        self._meters: dict[int, Service] = {}
        self._failed: dict[Hashable, str] = {}  # the last error in making a service, to log it once

    def start(self) -> None:
        self.reader.start()

    def stop(self) -> None:
        """Stop reading, and take every service off D-Bus."""
        self.reader.stop()
        services = [s for loads in self._channels.values() for s in loads]
        services += [s for groups in self._groups.values() for _, s in groups.values()]
        for service in [*services, *self._meters.values()]:
            service.close()
        self._channels.clear()
        self._groups.clear()
        self._meters.clear()

    def tick(self) -> bool:
        """Copy the newest readings into the services. Returns True, so that GLib calls it again."""
        try:
            snapshot = self.reader.snapshot()
            for relay in self.config.relays:
                if relay.loads == "groups":
                    self._update_groups(relay, snapshot.relays[relay.index])
                else:
                    self._update_channels(relay, snapshot.relays[relay.index])
            for hanblue in self.config.hanblues:
                self._update_meter(hanblue, snapshot.meters[hanblue.index])
        except Exception:  # a bug: log it, and carry on at the next tick rather than stop updating for good
            _LOGGER.exception("Updating the D-Bus services failed")
        return True

    def _update_channels(self, settings: RelayConfig, state: Any) -> None:
        services = self._channels.get(settings.index)
        if services is None:
            if state.info is None:
                return  # not reached yet
            services = self._make(settings.index, _label(settings),
                                  lambda: channel_loads(settings, state.info, state.reading, connect=self._connect))
            if services is None:
                return
            self._channels[settings.index] = services
        connected = bool(state.reachable)
        for service, channel in zip(services, settings.channels):
            service.update(channel_values(state.reading, channel, settings.phases[channel]), connected)

    def _update_groups(self, settings: RelayConfig, state: Any) -> None:
        if state.info is None:
            return  # not reached yet
        services = self._groups.setdefault(settings.index, {})
        if state.reading is not None:  # while the relay doesn't answer, its groups' services stay as they are
            self._follow_groups(settings, state.info, state.reading, services)
        connected = bool(state.reachable)
        for channels, service in services.values():
            service.update(group_values(state.reading, channels, settings.phases), connected)

    def _follow_groups(self, settings: RelayConfig, info: RelayInfo, reading: RelayReading,
                       services: dict[Group, tuple[tuple[Channel, ...], Service]]) -> None:
        """Make, close and make again the services of the relay's groups, so that they match the reading's groups."""
        label, groups = _label(settings), group_channels(reading)
        before = self._layouts.get(settings.index)
        if groups != before:
            if before is not None:
                _LOGGER.info("%s: the relay groups changed from %s to %s", label, _groups(before), _groups(groups))
            self._layouts[settings.index] = groups
            for group in {*(before or ()), *groups}:
                if (before or {}).get(group) != groups.get(group):  # its errors are news again, with its channels
                    self._failed.pop((settings.index, group), None)
        for group in [group for group in Group if group in services]:
            channels, service = services[group]
            if groups.get(group) != channels:
                del services[group]
                self._close(f"{label}, {group} ({channel_list(channels)})", service)
        for group, channels in groups.items():
            if group not in services:
                made = self._make((settings.index, group), f"{label}, {group} ({channel_list(channels)})",
                                  partial(group_load, settings, info, group, channels, reading,
                                          connect=self._connect))
                if made is not None:
                    services[group] = (channels, made)

    def _update_meter(self, settings: HANblueConfig, state: Any) -> None:
        service = self._meters.get(settings.index)
        if service is None:
            if state.info is None or not state.phases:
                return  # not reached yet, or no meter reading yet
            service = self._make(f"hanblue {settings.index}", f"HANblue® {settings.index} at {settings.address}",
                                 lambda: grid_service(settings, state.info, state.reading, state.phases,
                                                      connect=self._connect))
            if service is None:
                return
            self._meters[settings.index] = service
        service.update(grid_values(state.reading, state.phases), bool(state.reachable))

    def _make(self, key: Hashable, label: str, make: Callable[[], Any]) -> Any:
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

    @staticmethod
    def _close(label: str, service: Service) -> None:
        try:
            service.close()
        except Exception:  # the service is gone from the driver all the same; carry on with the others
            _LOGGER.exception("%s: taking %s off D-Bus failed", label, service.name)
            return
        _LOGGER.info("%s: took %s off D-Bus", label, service.name)


def _label(settings: RelayConfig) -> str:
    return f"Relay {settings.index} at {settings.address}"


def _groups(groups: Groups) -> str:
    """ "group1 (channel1, channel2, channel3) and group4 (channel4)" """
    parts = [f"{group} ({channel_list(channels)})" for group, channels in groups.items()]
    if len(parts) == 1:
        return parts[0]
    return f"{', '.join(parts[:-1])} and {parts[-1]}"

"""Reading the devices in the background, so that D-Bus never waits for a device.

A thread runs one asyncio loop with ion-lan's async clients. It reads each relay every relay_interval seconds and each
HANblue every hanblue_interval seconds, and after each reading it publishes a new Snapshot. The main thread, which runs
GLib's main loop and answers D-Bus, copies the latest snapshot into the services.

A device that can't be read has no reading until it can, so that Venus OS shows "---" rather than old values. That
includes a relay that is still starting, which answers 503 (ion-lan's DeviceNotReadyError) for a few seconds after it
powers up. Each problem is logged once, and again only when it changes.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Awaitable, Iterable
from dataclasses import replace
from typing import Union

from ion_lan import AsyncHANblue, AsyncSmartRelay, DeviceNotReadyError, IonLanError

from .config import Config, HANblueConfig, RelayConfig
from .state import MeterState, RelayState, Snapshot

_LOGGER = logging.getLogger(__name__)
_STARTING = "The relay is still starting, and has no readings until it has read its relays."

Client = Union[AsyncSmartRelay, AsyncHANblue]


class Reader:
    """Follows the configured devices on a thread of its own, and keeps a snapshot of what it last read."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._relays = {settings.index: RelayState() for settings in config.relays}
        self._meters = {settings.index: MeterState() for settings in config.hanblues}
        self._snapshot = Snapshot(dict(self._relays), dict(self._meters))
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopping: asyncio.Event | None = None
        self._started = threading.Event()
        self._problems: dict[str, str] = {}  # the error last logged for each device, to log each error once

    def snapshot(self) -> Snapshot:
        """What the reader last read. Safe from any thread: the reader replaces the snapshot whole."""
        return self._snapshot

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="ion-venus-os reader", daemon=True)
        self._thread.start()
        self._started.wait()

    def stop(self, timeout: float = 10) -> None:
        """Stop reading, and close the connections to the devices."""
        loop, stopping = self._loop, self._stopping
        if loop is not None and stopping is not None:
            try:
                loop.call_soon_threadsafe(stopping.set)
            except RuntimeError:
                pass  # the loop has ended already
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception:
            _LOGGER.exception("The reader stopped")
        finally:
            self._started.set()

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stopping = asyncio.Event()
        self._started.set()
        clients: list[Client] = []
        tasks: list[asyncio.Task[None]] = []
        try:
            for relay_settings in self.config.relays:
                try:
                    relay = AsyncSmartRelay(
                        relay_settings.address, port=relay_settings.port, https=relay_settings.https,
                        passcode=relay_settings.passcode, ca_cert=relay_settings.ca_cert, verify=relay_settings.verify,
                        client_cert=relay_settings.client_cert, client_key=relay_settings.client_key,
                    )
                except (IonLanError, ValueError, TypeError) as exc:  # settings it can never work with
                    self._relays[relay_settings.index] = RelayState(reachable=False)
                    self._report(_label("Relay", relay_settings), exc)
                    continue
                clients.append(relay)
                tasks.append(self._spawn(_label("Relay", relay_settings), self._follow_relay(relay_settings, relay)))
            for hanblue_settings in self.config.hanblues:
                try:
                    hanblue = AsyncHANblue(hanblue_settings.address, port=hanblue_settings.port)
                except (IonLanError, ValueError, TypeError) as exc:
                    self._meters[hanblue_settings.index] = MeterState(reachable=False)
                    self._report(_label("HANblue®", hanblue_settings), exc)
                    continue
                clients.append(hanblue)
                label = _label("HANblue®", hanblue_settings)
                tasks.append(self._spawn(label, self._follow_meter(hanblue_settings, hanblue)))
            self._publish()
            await self._stopping.wait()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for client in clients:
                await client.aclose()

    def _spawn(self, what: str, follow: Awaitable[None]) -> asyncio.Task[None]:
        async def guarded() -> None:
            try:
                await follow
            except Exception:  # a bug: say so, rather than leave the device's values frozen without a word
                _LOGGER.exception("Stopped following %s", what)

        return asyncio.ensure_future(guarded())

    def _publish(self) -> None:
        self._snapshot = Snapshot(dict(self._relays), dict(self._meters))

    async def _follow_relay(self, settings: RelayConfig, relay: AsyncSmartRelay) -> None:
        label, refresh_info = _label("Relay", settings), True
        while True:
            state = self._relays[settings.index]
            try:
                if refresh_info:  # who the relay is: its serial number names its services
                    state = replace(state, info=await relay.info())
                    refresh_info = False
                reading = await relay.read()
            except IonLanError as exc:  # DeviceNotReadyError too: for this cycle, as if the relay didn't answer
                self._relays[settings.index] = replace(state, reachable=False, reading=None)
                self._report(label, exc)
                refresh_info = True  # it may come back with other firmware, or be another relay
            else:
                self._relays[settings.index] = replace(state, reachable=True, reading=reading)
                self._report(label, None)
            self._publish()
            await asyncio.sleep(self.config.relay_interval)

    async def _follow_meter(self, settings: HANblueConfig, hanblue: AsyncHANblue) -> None:
        label, refresh_info = _label("HANblue®", settings), True
        while True:
            state = self._meters[settings.index]
            try:
                if refresh_info:  # who the HANblue® is: its device ID names its service
                    state = replace(state, info=await hanblue.info())
                    refresh_info = False
                reading = await hanblue.read()
            except IonLanError as exc:
                self._meters[settings.index] = replace(state, reachable=False, reading=None)
                self._report(label, exc)
                refresh_info = True
            else:
                phases = _merged(state.phases, (phase.phase for phase in reading.phases))
                self._meters[settings.index] = replace(state, reachable=True, reading=reading, phases=phases)
                self._report(label, None)
            self._publish()
            await asyncio.sleep(self.config.hanblue_interval)

    def _report(self, label: str, error: Exception | None) -> None:
        """Log an error once, until it changes; and log when it clears."""
        last = self._problems.get(label)
        if error is None:
            if last is not None:
                del self._problems[label]
                _LOGGER.info("%s: answers again", label)
            return
        message = _STARTING if isinstance(error, DeviceNotReadyError) else str(error)
        if message != last:
            self._problems[label] = message
            _LOGGER.warning("%s: %s", label, message)


def _label(kind: str, settings: RelayConfig | HANblueConfig) -> str:
    name = f" ({settings.name})" if settings.name else ""
    return f"{kind} {settings.index}{name} at {settings.address}"


def _merged(known: tuple[int, ...], reported: Iterable[int]) -> tuple[int, ...]:
    return tuple(sorted(set(known).union(reported)))

"""What the driver knows about each device: who it is, and what it last read.

The reader thread replaces these objects whole and never changes one it has published, so the main thread, which
answers D-Bus, can read a snapshot without locks.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ion_lan import HANblueInfo, MeterReading, RelayInfo, RelayReading


@dataclass(frozen=True)
class RelayState:
    """An iON Circuits relay. `info` stays once the driver has reached the relay. `reading` is None while the relay
    doesn't answer, so that Venus OS never shows an old reading as a new one. `reachable` is None until the first
    attempt to read the relay ends."""

    reachable: bool | None = None
    info: RelayInfo | None = None
    reading: RelayReading | None = None


@dataclass(frozen=True)
class MeterState:
    """A HANblue® and the meter it reads. `phases` are the phases the meter has reported so far, kept while it
    doesn't answer, so that its service keeps the same paths."""

    reachable: bool | None = None
    info: HANblueInfo | None = None
    reading: MeterReading | None = None
    phases: tuple[int, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    """Every device the driver follows, by the N of its [relay N] or [hanblue N] section."""

    relays: dict[int, RelayState] = field(default_factory=dict)
    meters: dict[int, MeterState] = field(default_factory=dict)

"""Hand-made readings for the unit tests, with values chosen so that each conversion is easy to check."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from ion_lan import ChannelReading, MeterReading, PhaseReading, RelayGroup, RelayMode, RelayReading

NOW = datetime(2026, 10, 31, 16, 0, tzinfo=timezone.utc)


def channel(number: int, **values: Any) -> ChannelReading:
    """A channel in a relay group of its own, as the relay leaves the factory, unless `group` says otherwise."""
    fields: dict[str, Any] = {
        "channel": number, "group": number, "relay_on": True, "voltage": 230.5, "current": 4.25,
        "active_power": 950.0, "apparent_power": 980.0, "power_factor": 0.97, "frequency": 50.012,
        "energy_imported": 125000.4, "energy_exported": 0.0, "voltage_thd": 0.031, "current_thd": 0.12,
    }
    fields.update(values)
    return ChannelReading(**fields)


def relay_reading(channels: tuple[ChannelReading, ...], *, stale: bool = False) -> RelayReading:
    """A reading whose groups are its channels' groups, and whose totals are the sums of its channels' values."""
    groups = tuple(
        RelayGroup(group=number, channels=tuple(c.channel for c in channels if c.group == number),
                   on=next(c.relay_on for c in channels if c.group == number), pending=None,
                   mode=RelayMode.SCHEDULE, mode_cause=None, mode_pending=None)
        for number in sorted({c.group for c in channels})
    )
    return RelayReading(
        time=NOW, stale=stale, channels=channels, groups=groups,
        active_power=sum(c.active_power for c in channels), energy_imported=sum(c.energy_imported for c in channels),
        energy_exported=sum(c.energy_exported for c in channels),
    )


def four_channel_reading(*, stale: bool = False, groups: Sequence[int] = (1, 2, 3, 4)) -> RelayReading:
    """Channel 2 exports, and channel 3 is off. `groups` is the group of each channel."""
    channels = (
        channel(1, group=groups[0]),
        channel(2, group=groups[1], voltage=229.0, current=3.6, active_power=-812.0, apparent_power=830.0,
                power_factor=-0.978, energy_imported=1500.0, energy_exported=64000.0),
        channel(3, group=groups[2], relay_on=False, current=0.0, active_power=0.0, apparent_power=0.0,
                power_factor=0.0),
        channel(4, group=groups[3]),
    )
    return relay_reading(channels, stale=stale)


def three_phase_reading() -> RelayReading:
    """A three-phase load on channels 1 to 3, in group 1, with different loads on L1 to L3; channel 4 in group 2."""
    channels = (
        channel(1, group=1, active_power=1000.0, apparent_power=1100.0),
        channel(2, group=1, voltage=231.5, active_power=500.0, apparent_power=600.0),
        channel(3, group=1, voltage=229.5, active_power=0.0, apparent_power=100.0),
        channel(4, group=2, current=0.48, active_power=100.0, apparent_power=110.0),
    )
    return relay_reading(channels)


def meter_reading(**values: Any) -> MeterReading:
    """A three-phase meter that reports no frequency, and no current on L2."""
    fields: dict[str, Any] = {
        "time": NOW, "supply_on": True, "active_power": 3010.0, "reactive_power": -120.0, "apparent_power": 3240.0,
        "current": 14.1, "power_factor": 0.93, "frequency": None, "neutral_current": None,
        "energy_imported": 4339000.0, "energy_exported": 15000.0, "reactive_energy_imported": 405000.0,
        "reactive_energy_exported": 95000.0, "active_tariff": 2, "tariffs": (),
        "phases": (PhaseReading(1, 231.0, 5.0, 1000.0, 0.94), PhaseReading(2, 229.5, None, 980.0, 0.92),
                   PhaseReading(3, 232.1, 4.5, 1030.0, 0.93)),
    }
    fields.update(values)
    return MeterReading(**fields)

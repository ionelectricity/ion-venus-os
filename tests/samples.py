"""Hand-made readings for the unit tests, with values chosen so that each conversion is easy to check."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ion_lan import ChannelReading, MeterReading, PhaseReading, RelayMode, RelayReading, RelayVariant

NOW = datetime(2026, 10, 31, 16, 0, tzinfo=timezone.utc)


def channel(number: int, **values: Any) -> ChannelReading:
    fields: dict[str, Any] = {
        "channel": number, "relay_on": True, "mode": RelayMode.MANUAL, "voltage": 230.5, "current": 4.25,
        "active_power": 950.0, "apparent_power": 980.0, "power_factor": 0.97, "frequency": 50.012,
        "energy_imported": 125000.4, "energy_exported": 0.0, "voltage_thd": 0.031, "current_thd": 0.12,
    }
    fields.update(values)
    return ChannelReading(**fields)


def relay_reading(
    variant: RelayVariant, channels: tuple[ChannelReading, ...], *, stale: bool = False, neutral: float | None = None
) -> RelayReading:
    """A reading whose totals are the sums of its channels' values, over L1 to L3 on a three-phase relay."""
    counted = channels[:3] if variant is RelayVariant.THREE_PHASE else channels
    return RelayReading(
        time=NOW, variant=variant, stale=stale, channels=channels,
        active_power=sum(c.active_power for c in counted), energy_imported=sum(c.energy_imported for c in counted),
        energy_exported=sum(c.energy_exported for c in counted), neutral_current=neutral,
    )


def four_channel_reading(*, stale: bool = False) -> RelayReading:
    """Channel 2 exports, and channel 3 is off."""
    channels = (
        channel(1),
        channel(2, voltage=229.0, current=3.6, active_power=-812.0, apparent_power=830.0, power_factor=-0.978,
                energy_imported=1500.0, energy_exported=64000.0),
        channel(3, relay_on=False, current=0.0, active_power=0.0, apparent_power=0.0, power_factor=0.0),
        channel(4),
    )
    return relay_reading(RelayVariant.FOUR_SINGLE_PHASE, channels, stale=stale)


def three_phase_reading() -> RelayReading:
    """L1 to L3 carry different loads, and channel 4 measures the neutral."""
    channels = (
        channel(1, active_power=1000.0, apparent_power=1100.0),
        channel(2, active_power=500.0, apparent_power=600.0),
        channel(3, active_power=0.0, apparent_power=100.0),
        channel(4, voltage=1.2, current=0.48, active_power=0.0, apparent_power=0.0),
    )
    return relay_reading(RelayVariant.THREE_PHASE, channels, neutral=0.48)


def meter_reading(**values: Any) -> MeterReading:
    """A three-phase meter that reports no frequency, and no current on L2."""
    fields: dict[str, Any] = {
        "time": NOW, "supply_on": True, "active_power": 3010.0, "reactive_power": -120.0, "apparent_power": 3240.0,
        "current": 14.1, "power_factor": 0.93, "frequency": None, "neutral_current": None,
        "energy_imported": 4339000.0, "energy_exported": 15000.0, "reactive_energy_imported": 405000.0,
        "reactive_energy_exported": 95000.0, "active_tariff": 2, "tariffs": (),
        "phases": (PhaseReading(1, 231.0, 5.0, 1000.0), PhaseReading(2, 229.5, None, 980.0),
                   PhaseReading(3, 232.1, 4.5, 1030.0)),
    }
    fields.update(values)
    return MeterReading(**fields)

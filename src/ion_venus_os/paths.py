"""What the driver publishes on D-Bus: the measurement paths of each service, with their values in Venus OS's units.

Venus OS reads a grid meter and an AC load from the same paths (the "dbus" page of Victron's Venus OS wiki): power in
watts, voltage in volts, current in amperes, energy in kilowatt-hours and frequency in hertz. A value the device
doesn't report is None, which velib sends as Venus OS's invalid value, shown as "---".

The functions are pure: each takes a reading from ion-lan, or None while there is none, and returns every path of
its service with its value. A service creates its paths from the first result and then only changes their values,
so a function always returns the same paths for the same arguments, whatever the reading holds.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Optional

from ion_lan import ChannelReading, MeterReading, RelayReading

Values = dict[str, Optional[float]]

THREE_PHASES = (1, 2, 3)  # on a three-phase relay, channels 1 to 3 are L1 to L3; channel 4 is the neutral


def grid_values(reading: MeterReading | None, phases: Sequence[int]) -> Values:
    """A HANblue's meter, as Venus OS reads a grid meter. `phases` are the phases the service has paths for."""
    by_phase = {} if reading is None else {phase.phase: phase for phase in reading.phases}
    values = _totals(
        reading,
        power=_get(reading, "active_power"),
        power_factor=_get(reading, "power_factor"),
        frequency=_get(reading, "frequency"),
    )
    for number in phases:
        phase = by_phase.get(number)
        values[f"/Ac/L{number}/Voltage"] = _get(phase, "voltage")
        values[f"/Ac/L{number}/Current"] = _get(phase, "current")
        values[f"/Ac/L{number}/Power"] = _get(phase, "active_power")
    return values


def channel_values(reading: RelayReading | None, channel: int, phase: int) -> Values:
    """One channel of a relay with four single-phase channels, as Venus OS reads an AC load on `phase`."""
    found = _channel(reading, channel)
    values = _totals(
        found,
        power=_get(found, "active_power"),
        power_factor=_get(found, "power_factor"),
        frequency=_get(found, "frequency"),
    )
    values.update(_line(phase, found))
    return values


def three_phase_values(reading: RelayReading | None) -> Values:
    """A three-phase relay, as Venus OS reads an AC load on three phases. Venus OS has no path for the neutral."""
    live = None if reading is None or reading.stale else reading
    lines = [_channel(live, number) for number in THREE_PHASES]
    values = _totals(
        live,
        power=_get(live, "active_power"),
        power_factor=_power_factor(lines),
        frequency=_get(lines[0], "frequency"),
    )
    for number, found in zip(THREE_PHASES, lines):
        values.update(_line(number, found))
    return values


def text(path: str, value: Any) -> str:
    """The text Venus OS shows for a measurement, for velib's gettextcallback."""
    if value is None:
        return "---"
    for ending, unit, digits in _TEXTS:
        if path.endswith(ending):
            return f"{value:.{digits}f}{unit}"
    return str(value)


# The endings of the measurement paths, the unit Venus OS shows after each and the digits it shows.
_TEXTS = (
    ("/Energy/Forward", " kWh", 2),
    ("/Energy/Reverse", " kWh", 2),
    ("/PowerFactor", "", 3),
    ("/Power", " W", 0),
    ("/Voltage", " V", 1),
    ("/Current", " A", 2),
    ("/Frequency", " Hz", 2),
)


def _get(item: Any, attribute: str) -> float | None:
    return None if item is None else getattr(item, attribute)


def _kwh(watt_hours: float | None) -> float | None:
    return None if watt_hours is None else watt_hours / 1000


def _totals(source: Any, *, power: float | None, power_factor: float | None, frequency: float | None) -> Values:
    """The paths for the whole service. `source` has the energy counters, in watt-hours."""
    return {
        "/Ac/Power": power,
        "/Ac/PowerFactor": power_factor,
        "/Ac/Frequency": frequency,
        "/Ac/Energy/Forward": _kwh(_get(source, "energy_imported")),
        "/Ac/Energy/Reverse": _kwh(_get(source, "energy_exported")),
    }


def _line(number: int, channel: ChannelReading | None) -> Values:
    """The paths of one phase, from the relay channel that measures it."""
    line = f"/Ac/L{number}"
    return {
        f"{line}/Voltage": _get(channel, "voltage"),
        f"{line}/Current": _get(channel, "current"),
        f"{line}/Power": _get(channel, "active_power"),
        f"{line}/PowerFactor": _get(channel, "power_factor"),
        f"{line}/Energy/Forward": _kwh(_get(channel, "energy_imported")),
        f"{line}/Energy/Reverse": _kwh(_get(channel, "energy_exported")),
    }


def _channel(reading: RelayReading | None, number: int) -> ChannelReading | None:
    """A channel's reading, or None while the relay has no reading or its measurements are stale (over 30 s old)."""
    if reading is None or reading.stale:
        return None
    return next((channel for channel in reading.channels if channel.channel == number), None)


def _power_factor(lines: Sequence[ChannelReading | None]) -> float | None:
    """The power factor of the three phases together: their active power over their apparent power."""
    if any(line is None for line in lines):
        return None
    apparent = sum(line.apparent_power for line in lines if line is not None)
    if apparent <= 0:
        return None
    return sum(line.active_power for line in lines if line is not None) / apparent

"""What the driver publishes on D-Bus: the measurement paths of each service, with their values in Venus OS's units.

Venus OS reads a grid meter and an AC load from the same paths (the "dbus" page of Victron's Venus OS wiki): power in
watts, voltage in volts, current in amperes, energy in kilowatt-hours and frequency in hertz. The wiki doesn't list
/Ac/Frequency for these services, but Victron's own energy meter driver publishes it for every role, so the driver does
too. A value the device doesn't report is None, which velib sends as Venus OS's invalid value, shown as "---".

The functions are pure: each takes a reading from ion-lan, or None while there is none, and returns every path of
its service with its value. A service creates its paths from the first result and then only changes their values,
so a function always returns the same paths for the same arguments, whatever the reading holds.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Optional

from ion_lan import Channel, ChannelReading, Group, MeterReading, RelayReading

Values = dict[str, Optional[float]]
Groups = dict[Group, tuple[Channel, ...]]  # the channels of each relay group, by group id


def grid_values(reading: MeterReading | None, phases: Sequence[int]) -> Values:
    """A HANblue's meter, as Venus OS reads a grid meter. `phases` are the phases the service has paths for."""
    by_phase = {} if reading is None else {phase.phase: phase for phase in reading.phases}
    values = _totals(
        power=_get(reading, "active_power"),
        power_factor=_get(reading, "power_factor"),
        frequency=_get(reading, "frequency"),
        imported=_get(reading, "energy_imported"),
        exported=_get(reading, "energy_exported"),
    )
    for number in phases:
        phase = by_phase.get(number)
        values[f"/Ac/L{number}/Voltage"] = _get(phase, "voltage")
        values[f"/Ac/L{number}/Current"] = _get(phase, "current")
        values[f"/Ac/L{number}/Power"] = _get(phase, "active_power")
    return values


def channel_values(reading: RelayReading | None, channel: Channel, phase: int) -> Values:
    """One channel of a relay, as Venus OS reads an AC load on `phase` (1 to 3), with the power factor the relay
    measures."""
    found = _channel(reading, channel)
    power_factor = _get(found, "power_factor")
    values = _totals(
        power=_get(found, "active_power"),
        power_factor=power_factor,
        frequency=_get(found, "frequency"),
        imported=_get(found, "energy_imported"),
        exported=_get(found, "energy_exported"),
    )
    values.update(_line(phase, [found], power_factor))
    return values


def group_channels(reading: RelayReading) -> Groups:
    """The relay groups that exist, in id order, each with its channels in id order, such as
    {"group1": ("channel1", "channel2", "channel3"), "group4": ("channel4",)}.

    They come from each channel's group, which is the relay's group map and covers all four channels. While an
    installer regroups the channels, reading.groups can leave a group out of one reading (ion-lan's data model says
    so), and the group's load would then vanish for that reading."""
    found: dict[Group, list[Channel]] = {}
    for channel in Channel:
        if channel in reading.channels:
            found.setdefault(reading.channels[channel].group, []).append(channel)
    return {group: tuple(found[group]) for group in Group if group in found}


def group_values(reading: RelayReading | None, channels: Sequence[Channel], phases: Mapping[Channel, int]) -> Values:
    """A relay group, as Venus OS reads an AC load: `channels` are the group's channels and `phases` the phase of
    each of the relay's four channels, 1 to 3, by channel id.

    Each phase that the group's channels are on gets the sum of their power, current and energy, the voltage of the
    first of them (channels on one phase measure the same voltage), and their active power over their apparent power
    as its power factor. The group's power, power factor and energy are those of all its channels, and its frequency
    is its first channel's."""
    live = None if reading is None or reading.stale else reading
    found = [_channel(live, channel) for channel in channels]
    power = _sum(found, "active_power")
    values = _totals(
        power=power,
        power_factor=_ratio(power, _sum(found, "apparent_power")),
        frequency=_get(found[0], "frequency"),
        imported=_sum(found, "energy_imported"),
        exported=_sum(found, "energy_exported"),
    )
    for phase in sorted({phases[channel] for channel in channels}):
        on_phase = [measured for channel, measured in zip(channels, found) if phases[channel] == phase]
        active = _sum(on_phase, "active_power")
        values.update(_line(phase, on_phase, _ratio(active, _sum(on_phase, "apparent_power"))))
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


def _sum(channels: Sequence[ChannelReading | None], attribute: str) -> float | None:
    """The sum of the channels' values, or None when one of the channels has no reading."""
    if not channels or any(channel is None for channel in channels):
        return None
    return sum(getattr(channel, attribute) for channel in channels)


def _ratio(active: float | None, apparent: float | None) -> float | None:
    """A power factor, active over apparent power: none for a load that draws nothing."""
    if active is None or apparent is None or apparent <= 0:
        return None
    return active / apparent


def _kwh(watt_hours: float | None) -> float | None:
    return None if watt_hours is None else watt_hours / 1000


def _totals(*, power: float | None, power_factor: float | None, frequency: float | None, imported: float | None,
            exported: float | None) -> Values:
    """The paths for the whole service, with the energy counters in watt-hours."""
    return {
        "/Ac/Power": power,
        "/Ac/PowerFactor": power_factor,
        "/Ac/Frequency": frequency,
        "/Ac/Energy/Forward": _kwh(imported),
        "/Ac/Energy/Reverse": _kwh(exported),
    }


def _line(number: int, channels: Sequence[ChannelReading | None], power_factor: float | None) -> Values:
    """The paths of one phase, from the relay channels on it."""
    line = f"/Ac/L{number}"
    return {
        f"{line}/Voltage": _get(channels[0], "voltage"),
        f"{line}/Current": _sum(channels, "current"),
        f"{line}/Power": _sum(channels, "active_power"),
        f"{line}/PowerFactor": power_factor,
        f"{line}/Energy/Forward": _kwh(_sum(channels, "energy_imported")),
        f"{line}/Energy/Reverse": _kwh(_sum(channels, "energy_exported")),
    }


def _channel(reading: RelayReading | None, channel: Channel) -> ChannelReading | None:
    """A channel's reading, or None while the relay has no reading or its measurements are stale (over 30 s old)."""
    if reading is None or reading.stale:
        return None
    return reading.channels.get(channel)

"""The paths each service publishes, and their values in Venus OS's units."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from ion_venus_os.paths import channel_values, grid_values, text, three_phase_values

from .samples import four_channel_reading, meter_reading, three_phase_reading


def test_a_three_phase_meter_as_a_grid_meter() -> None:
    assert grid_values(meter_reading(), (1, 2, 3)) == {
        "/Ac/Power": 3010.0,
        "/Ac/PowerFactor": 0.93,
        "/Ac/Frequency": None,  # the meter doesn't report it
        "/Ac/Energy/Forward": 4339.0,  # kWh, from the meter's 4,339,000 Wh
        "/Ac/Energy/Reverse": 15.0,
        "/Ac/L1/Voltage": 231.0, "/Ac/L1/Current": 5.0, "/Ac/L1/Power": 1000.0,
        "/Ac/L2/Voltage": 229.5, "/Ac/L2/Current": None, "/Ac/L2/Power": 980.0,
        "/Ac/L3/Voltage": 232.1, "/Ac/L3/Current": 4.5, "/Ac/L3/Power": 1030.0,
    }


def test_the_paths_stay_the_same_whatever_the_reading_holds() -> None:
    """A service makes its paths once, from its first values, so they mustn't depend on the reading."""
    full = grid_values(meter_reading(), (1, 2, 3))
    assert grid_values(None, (1, 2, 3)) == dict.fromkeys(full)  # no reading yet: every value is invalid
    one_phase = grid_values(meter_reading(phases=meter_reading().phases[:1]), (1, 2, 3))
    assert one_phase.keys() == full.keys() and one_phase["/Ac/L3/Voltage"] is None
    assert channel_values(None, 2, 3) == dict.fromkeys(channel_values(four_channel_reading(), 2, 3))
    assert three_phase_values(None) == dict.fromkeys(three_phase_values(three_phase_reading()))


def test_a_channel_as_an_ac_load_on_its_phase() -> None:
    assert channel_values(four_channel_reading(), 2, 3) == {
        "/Ac/Power": -812.0,  # exporting
        "/Ac/PowerFactor": -0.978,
        "/Ac/Frequency": 50.012,
        "/Ac/Energy/Forward": 1.5,
        "/Ac/Energy/Reverse": 64.0,
        "/Ac/L3/Voltage": 229.0,
        "/Ac/L3/Current": 3.6,
        "/Ac/L3/Power": -812.0,
        "/Ac/L3/PowerFactor": -0.978,
        "/Ac/L3/Energy/Forward": 1.5,
        "/Ac/L3/Energy/Reverse": 64.0,
    }


def test_a_three_phase_relay_as_one_ac_load() -> None:
    values = three_phase_values(three_phase_reading())
    assert values["/Ac/Power"] == 1500.0  # L1 to L3
    assert values["/Ac/PowerFactor"] == pytest.approx(1500.0 / 1800.0)  # their active over their apparent power
    assert values["/Ac/Frequency"] == 50.012
    assert values["/Ac/Energy/Forward"] == pytest.approx(375.0012)  # 3 x 125,000.4 Wh
    assert (values["/Ac/L1/Power"], values["/Ac/L2/Power"], values["/Ac/L3/Power"]) == (1000.0, 500.0, 0.0)
    assert values["/Ac/L2/Energy/Forward"] == pytest.approx(125.0004)
    assert not [path for path in values if path.startswith(("/Ac/L4", "/Ac/N"))]  # Venus OS has no neutral path


def test_three_phases_that_carry_nothing_have_no_power_factor() -> None:
    reading = three_phase_reading()
    idle = tuple(dataclasses.replace(line, active_power=0.0, apparent_power=0.0) for line in reading.channels)
    values = three_phase_values(dataclasses.replace(reading, channels=idle, active_power=0.0))
    assert values["/Ac/PowerFactor"] is None and values["/Ac/Power"] == 0.0


def test_a_stale_reading_publishes_no_values() -> None:
    """The relay answers, but its measurements are over 30 s old, so Venus OS mustn't take them for new ones."""
    assert set(channel_values(four_channel_reading(stale=True), 1, 1).values()) == {None}
    assert set(three_phase_values(dataclasses.replace(three_phase_reading(), stale=True)).values()) == {None}


def test_a_channel_the_reading_lacks_has_no_values() -> None:
    reading = four_channel_reading()
    three_channels = dataclasses.replace(reading, channels=reading.channels[:3])
    assert set(channel_values(three_channels, 4, 1).values()) == {None}


@pytest.mark.parametrize(
    ("path", "value", "shown"),
    [
        ("/Ac/Power", 1499.6, "1500 W"),
        ("/Ac/L2/Power", -812.0, "-812 W"),
        ("/Ac/L1/Voltage", 230.46, "230.5 V"),
        ("/Ac/L1/Current", 4.25, "4.25 A"),
        ("/Ac/Energy/Forward", 4339.0, "4339.00 kWh"),
        ("/Ac/L3/Energy/Reverse", 0.0, "0.00 kWh"),
        ("/Ac/PowerFactor", 0.93, "0.930"),
        ("/Ac/L1/PowerFactor", -0.978, "-0.978"),
        ("/Ac/Frequency", 50.012, "50.01 Hz"),
        ("/Ac/L1/Voltage", None, "---"),
        ("/ProductName", "iON HANblue", "iON HANblue"),
    ],
)
def test_text(path: str, value: Any, shown: str) -> None:
    assert text(path, value) == shown

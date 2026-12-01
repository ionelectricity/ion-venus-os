"""The paths each service publishes, and their values in Venus OS's units."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from ion_venus_os.paths import channel_values, grid_values, group_channels, group_values, text

from .samples import four_channel_reading, meter_reading, three_phase_reading

PHASES = (1, 2, 3, 1)  # L1, L2, L3 and L1 for channels 1 to 4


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
    group = group_values(three_phase_reading(), (1, 2, 3), PHASES)
    assert group_values(None, (1, 2, 3), PHASES) == dict.fromkeys(group)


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


def test_the_channels_of_each_relay_group() -> None:
    assert group_channels(four_channel_reading()) == {1: (1,), 2: (2,), 3: (3,), 4: (4,)}  # as from the factory
    assert group_channels(three_phase_reading()) == {1: (1, 2, 3), 2: (4,)}
    assert group_channels(four_channel_reading(groups=(2, 1, 2, 1))) == {1: (2, 4), 2: (1, 3)}


def test_the_groups_come_from_the_channels_even_while_the_reading_lacks_one() -> None:
    """While an installer regroups the channels, a reading can lack a group that its channels are in."""
    reading = four_channel_reading(groups=(1, 1, 1, 2))
    torn = dataclasses.replace(reading, groups=reading.groups[:1])
    assert group_channels(torn) == {1: (1, 2, 3), 2: (4,)}


def test_a_group_across_three_phases_as_one_three_phase_load() -> None:
    values = group_values(three_phase_reading(), (1, 2, 3), PHASES)
    assert values["/Ac/Power"] == 1500.0  # channels 1 to 3; channel 4 is in another group
    assert values["/Ac/PowerFactor"] == pytest.approx(1500.0 / 1800.0)  # their active over their apparent power
    assert values["/Ac/Frequency"] == 50.012
    assert values["/Ac/Energy/Forward"] == pytest.approx(375.0012)  # 3 x 125,000.4 Wh
    assert values["/Ac/Energy/Reverse"] == 0.0
    assert (values["/Ac/L1/Power"], values["/Ac/L2/Power"], values["/Ac/L3/Power"]) == (1000.0, 500.0, 0.0)
    assert (values["/Ac/L1/Voltage"], values["/Ac/L2/Voltage"], values["/Ac/L3/Voltage"]) == (230.5, 231.5, 229.5)
    assert values["/Ac/L1/Current"] == 4.25
    assert values["/Ac/L1/PowerFactor"] == pytest.approx(1000.0 / 1100.0)
    assert values["/Ac/L3/PowerFactor"] == 0.0  # 0 W of 100 VA
    assert values["/Ac/L2/Energy/Forward"] == pytest.approx(125.0004)
    assert sorted({path.split("/")[2] for path in values if path.startswith("/Ac/L")}) == ["L1", "L2", "L3"]


def test_a_group_on_one_phase_adds_its_channels_up() -> None:
    """Channels 2 and 3 in group 2, both on L2: one single-phase load, with no paths for L1 or L3."""
    values = group_values(four_channel_reading(groups=(1, 2, 2, 3)), (2, 3), (1, 2, 2, 1))
    assert values == {
        "/Ac/Power": -812.0,  # channel 2 exports 812 W, and channel 3 is off
        "/Ac/PowerFactor": pytest.approx(-812.0 / 830.0),
        "/Ac/Frequency": 50.012,
        "/Ac/Energy/Forward": pytest.approx(126.5004),  # 1,500 + 125,000.4 Wh
        "/Ac/Energy/Reverse": 64.0,
        "/Ac/L2/Voltage": 229.0,  # the first channel's: both measure L2
        "/Ac/L2/Current": 3.6,
        "/Ac/L2/Power": -812.0,
        "/Ac/L2/PowerFactor": pytest.approx(-812.0 / 830.0),
        "/Ac/L2/Energy/Forward": pytest.approx(126.5004),
        "/Ac/L2/Energy/Reverse": 64.0,
    }


def test_a_group_with_two_channels_on_one_of_its_phases() -> None:
    values = group_values(four_channel_reading(groups=(1, 1, 2, 1)), (1, 2, 4), PHASES)  # L1, L2 and L1
    assert sorted({path.split("/")[2] for path in values if path.startswith("/Ac/L")}) == ["L1", "L2"]
    assert (values["/Ac/L1/Power"], values["/Ac/L1/Current"], values["/Ac/L1/Voltage"]) == (1900.0, 8.5, 230.5)
    assert values["/Ac/L1/PowerFactor"] == pytest.approx(1900.0 / 1960.0)
    assert values["/Ac/L2/Power"] == -812.0
    assert values["/Ac/Power"] == 1088.0
    assert values["/Ac/PowerFactor"] == pytest.approx(1088.0 / 2790.0)
    assert values["/Ac/Energy/Forward"] == pytest.approx(251.5008)


def test_a_group_that_draws_nothing_has_no_power_factor() -> None:
    reading = three_phase_reading()
    idle = tuple(dataclasses.replace(line, active_power=0.0, apparent_power=0.0, current=0.0)
                 for line in reading.channels)
    values = group_values(dataclasses.replace(reading, channels=idle, active_power=0.0), (1, 2, 3), PHASES)
    assert values["/Ac/PowerFactor"] is None and values["/Ac/L2/PowerFactor"] is None
    assert values["/Ac/Power"] == 0.0 and values["/Ac/L2/Current"] == 0.0


def test_a_stale_reading_publishes_no_values() -> None:
    """The relay answers, but its measurements are over 30 s old, so Venus OS mustn't take them for new ones."""
    assert set(channel_values(four_channel_reading(stale=True), 1, 1).values()) == {None}
    stale = dataclasses.replace(three_phase_reading(), stale=True)
    assert set(group_values(stale, (1, 2, 3), PHASES).values()) == {None}


def test_a_channel_the_reading_lacks_has_no_values() -> None:
    reading = four_channel_reading()
    three_channels = dataclasses.replace(reading, channels=reading.channels[:3])
    assert set(channel_values(three_channels, 4, 1).values()) == {None}
    group = group_values(three_channels, (3, 4), PHASES)
    assert group["/Ac/Power"] is None and group["/Ac/L1/Power"] is None  # no sums without channel 4
    assert group["/Ac/L3/Power"] == 0.0  # channel 3 is there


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

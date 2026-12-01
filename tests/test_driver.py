"""The driver's services, read back over the test bus, while the simulated relay changes: its relay groups, stale
measurements, a restart and an outage. The test ticks the driver itself, as GLib's main loop does every second."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from ion_venus_os.config import Config, RelayConfig

from .conftest import Simulator
from .test_services import items, phases_present

GROUP = "com.victronenergy.acload.ion_relay_1_group_{}"
PHASES = (1, 2, 3, 1)  # L1, L2, L3 and L1 for channels 1 to 4


def relay(simulator: Simulator, **settings: Any) -> RelayConfig:
    return RelayConfig(index=1, address="127.0.0.1", position=1, name="Workshop", port=simulator.port, https=False,
                       phases=PHASES, **settings)


@contextmanager
def running(connect: Callable[[], Any], *relays: RelayConfig) -> Iterator[Any]:
    """The driver for `relays`, read every 0.2 s, with its services on the test bus."""
    from ion_venus_os.driver import Driver

    driver = Driver(Config(relays=relays, relay_interval=0.2), connect=connect)
    driver.start()
    try:
        yield driver
    finally:
        driver.stop()


def until(driver: Any, condition: Callable[[], bool], timeout: float = 20) -> None:
    """Tick the driver until `condition` holds. A service that isn't on the bus yet makes it false."""
    import dbus

    deadline = time.monotonic() + timeout
    while True:
        driver.tick()
        try:
            if condition():
                return
        except dbus.exceptions.DBusException:
            pass
        if time.monotonic() > deadline:
            raise AssertionError(f"still not true after {timeout} s")
        time.sleep(0.1)


def loads(reader: Any) -> list[str]:
    return sorted(str(name) for name in reader.list_names() if str(name).startswith("com.victronenergy.acload."))


def messages(caplog: pytest.LogCaptureFixture, text: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name.startswith("ion_venus_os") and text in r.getMessage()]


def test_the_loads_follow_the_relay_groups(
    connect: Callable[[], Any], reader: Any, localsettings: Path, grouped_relay: Simulator,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="ion_venus_os")
    with running(connect, relay(grouped_relay, loads="groups")) as driver:
        until(driver, lambda: loads(reader) == [GROUP.format(1), GROUP.format(2)])
        first, second = items(reader, GROUP.format(1)), items(reader, GROUP.format(2))
        assert first["/CustomName"][0] == "Workshop, group 1: channels 1, 2, 3"
        assert phases_present(first) == ["L1", "L2", "L3"] and "/PhaseSetting" not in first  # three-phase
        assert first["/Ac/Power"][0] == sum(first[f"/Ac/L{n}/Power"][0] for n in (1, 2, 3))
        assert first["/Ac/L2/Power"][0] < 0  # the simulated inverter on channel 2 exports
        assert second["/CustomName"][0] == "Workshop, group 2: channel 4"
        assert phases_present(second) == ["L1"] and second["/PhaseSetting"][0] == 1
        assert (first["/DeviceInstance"][0], second["/DeviceInstance"][0]) == (50, 51)

        grouped_relay.control({"groups": [1, 2, 2, 3]})  # an installer regroups the channels
        until(driver, lambda: loads(reader) == [GROUP.format(n) for n in (1, 2, 3)]
              and items(reader, GROUP.format(1))["/CustomName"][0] == "Workshop, group 1: channel 1")
        found = {n: items(reader, GROUP.format(n)) for n in (1, 2, 3)}
        assert [found[n]["/CustomName"][0] for n in (2, 3)] == ["Workshop, group 2: channels 2, 3",
                                                                "Workshop, group 3: channel 4"]
        assert [phases_present(found[n]) for n in (1, 2, 3)] == [["L1"], ["L2", "L3"], ["L1"]]
        assert [found[n].get("/PhaseSetting", (None,))[0] for n in (1, 2, 3)] == [1, None, 1]
        assert [found[n]["/DeviceInstance"][0] for n in (1, 2, 3)] == [50, 51, 52]  # each group keeps its own

        grouped_relay.control({"groups": [1, 1, 1, 1]})
        until(driver, lambda: loads(reader) == [GROUP.format(1)])
        until(driver, lambda: items(reader, GROUP.format(1))["/CustomName"][0]
              == "Workshop, group 1: channels 1, 2, 3, 4")
        only = items(reader, GROUP.format(1))
        assert phases_present(only) == ["L1", "L2", "L3"] and only["/DeviceInstance"][0] == 50
        for _ in range(10):  # more readings of the same groups change nothing
            driver.tick()
            time.sleep(0.1)
    assert messages(caplog, "the relay groups changed") == [
        "Relay 1 at 127.0.0.1: the relay groups changed from groups 1 (channels 1, 2, 3) and 2 (channel 4) to "
        "groups 1 (channel 1), 2 (channels 2, 3) and 3 (channel 4)",
        "Relay 1 at 127.0.0.1: the relay groups changed from groups 1 (channel 1), 2 (channels 2, 3) and "
        "3 (channel 4) to group 1 (channels 1, 2, 3, 4)",
    ]
    assert len(messages(caplog, "published as")) == 6  # group 1 three times, group 2 twice, group 3 once
    assert messages(caplog, f"took {GROUP.format(3)} off D-Bus") == [
        f"Relay 1 at 127.0.0.1, group 3 (channel 4): took {GROUP.format(3)} off D-Bus"
    ]
    assert loads(reader) == []  # the driver stopped


def test_a_relay_that_cant_be_read_shows_dashes(
    connect: Callable[[], Any], reader: Any, localsettings: Path, grouped_relay: Simulator
) -> None:
    def measured() -> set[Any]:
        return {value for path, (value, _) in items(reader, GROUP.format(1)).items() if path.startswith("/Ac/")}

    with running(connect, relay(grouped_relay, loads="groups")) as driver:
        until(driver, lambda: None not in measured())

        grouped_relay.control({"data_state": "old"})  # its measurements are over 30 s old
        until(driver, lambda: measured() == {None})
        assert items(reader, GROUP.format(1))["/Connected"][0] == 1  # it answers, though
        grouped_relay.control({"data_state": "fresh"})
        until(driver, lambda: None not in measured())

        grouped_relay.control({"not_ready": 8})  # it restarts, and answers 503 until it has read its relays
        until(driver, lambda: items(reader, GROUP.format(1))["/Connected"][0] == 0)
        assert measured() == {None} and items(reader, GROUP.format(2))["/Ac/Power"] == (None, "---")
        assert loads(reader) == [GROUP.format(1), GROUP.format(2)]  # the groups' loads stay
        until(driver, lambda: items(reader, GROUP.format(1))["/Connected"][0] == 1, timeout=30)
        assert None not in measured()

        grouped_relay.stop()
        until(driver, lambda: items(reader, GROUP.format(1))["/Connected"][0] == 0)
        assert measured() == {None} and loads(reader) == [GROUP.format(1), GROUP.format(2)]


def test_a_group_that_cant_be_published_is_news_again_after_a_regroup(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A group whose service can't be made is logged once, however many ticks try again, and once more when a regroup
    changes its channels, with them."""
    pytest.importorskip("dbus")
    from ion_venus_os import driver as module
    from ion_venus_os.state import RelayState, Snapshot

    from .samples import four_channel_reading
    from .test_services import relay_info

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the name is taken")

    monkeypatch.setattr(module, "group_load", refuse)
    caplog.set_level(logging.INFO, logger="ion_venus_os")
    settings = RelayConfig(index=1, address="127.0.0.1", position=1, loads="groups")
    driver = module.Driver(Config(relays=(settings,)))  # never started: the test hands it the readings

    class Reader:
        snapshot: Callable[[], Snapshot]

    driver.reader = Reader()  # type: ignore[assignment]
    for groups in ((1, 1, 1, 2), (1, 1, 1, 2), (1, 1, 2, 2), (1, 1, 2, 2)):
        state = RelayState(reachable=True, info=relay_info(), reading=four_channel_reading(groups=groups))
        driver.reader.snapshot = lambda state=state: Snapshot(relays={1: state})  # type: ignore[misc]
        driver.tick()
        driver.tick()
    assert messages(caplog, "can't publish") == [
        f"Relay 1 at 127.0.0.1, group {number}: can't publish it on D-Bus: the name is taken"
        for number in ("1 (channels 1, 2, 3)", "2 (channel 4)", "1 (channels 1, 2)", "2 (channels 3, 4)")
    ]


def test_channel_loads_stay_as_they_are_when_the_groups_change(
    connect: Callable[[], Any], reader: Any, localsettings: Path, grouped_relay: Simulator,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="ion_venus_os")
    names = ["com.victronenergy.acload.ion_relay_1_1", "com.victronenergy.acload.ion_relay_1_2"]
    with running(connect, relay(grouped_relay, channels=(1, 2))) as driver:
        until(driver, lambda: loads(reader) == names and items(reader, names[1])["/Connected"][0] == 1)
        before = {name: items(reader, name) for name in names}
        grouped_relay.control({"groups": [1, 2, 2, 3]})

        def regrouped() -> bool:
            state = driver.reader.snapshot().relays[1]
            return state.reading is not None and [c.group for c in state.reading.channels] == [1, 2, 2, 3]

        until(driver, regrouped)
        driver.tick()
        after = {name: items(reader, name) for name in names}
        assert loads(reader) == names
        for name in names:
            unchanged = ("/CustomName", "/DeviceInstance", "/PhaseSetting")
            assert [after[name][path] for path in unchanged] == [before[name][path] for path in unchanged]
            assert after[name].keys() == before[name].keys()
    assert messages(caplog, "relay groups") == [] and len(messages(caplog, "published as")) == 2

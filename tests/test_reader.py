"""The reader, against the simulated devices."""

from __future__ import annotations

import dataclasses
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from ion_venus_os.config import Config, HANblueConfig, RelayConfig
from ion_venus_os.reader import Reader

from .conftest import Simulator, closed_port


def wait_for(condition: Callable[[], bool], timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"still not true after {timeout} s")
        time.sleep(0.05)


def relay_settings(port: int, index: int = 1, **settings: Any) -> RelayConfig:
    return RelayConfig(
        index=index, address="127.0.0.1", position=1, name=f"Relay {index}", port=port, https=False, **settings
    )


def hanblue_settings(port: int, index: int = 1) -> HANblueConfig:
    return HANblueConfig(index=index, address="127.0.0.1", name="Main meter", port=port)


@contextmanager
def reading(*relays: RelayConfig, hanblues: tuple[HANblueConfig, ...] = ()) -> Iterator[Reader]:
    """A reader that reads every 0.2 s."""
    reader = Reader(Config(relays=relays, hanblues=hanblues, relay_interval=0.2, hanblue_interval=0.2))
    reader.start()
    try:
        yield reader
    finally:
        reader.stop()


def warnings_from_the_driver(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name.startswith("ion_venus_os") and r.levelname == "WARNING"]


def test_relays_and_a_hanblue(relay: Simulator, grouped_relay: Simulator, hanblue: Simulator) -> None:
    with reading(relay_settings(relay.port, 1), relay_settings(grouped_relay.port, 2, loads="groups"),
                 hanblues=(hanblue_settings(hanblue.port),)) as reader:
        wait_for(lambda: all(state.reachable for state in (*reader.snapshot().relays.values(),
                                                           *reader.snapshot().meters.values())))
        snapshot = reader.snapshot()
        single, grouped, meter = snapshot.relays[1], snapshot.relays[2], snapshot.meters[1]
        assert single.info is not None and single.reading is not None
        assert (single.info.serial_number, single.info.firmware_version) == ("SIM00001", "2.3.0")
        assert 220 < single.reading.channels["channel1"].voltage < 240
        assert single.reading.channels["channel2"].active_power < 0  # the simulated inverter on channel2 exports
        assert [c.group for c in single.reading.channels.values()] == ["group1", "group2", "group3", "group4"]
        assert grouped.reading is not None
        assert {group: found.channels for group, found in grouped.reading.groups.items()} == {
            "group1": ("channel1", "channel2", "channel3"), "group2": ("channel4",)
        }
        assert meter.info is not None and meter.info.device_id == "sim-hanblue-0001"
        assert meter.reading is not None and meter.reading.energy_imported > 4_000_000  # Wh
        assert meter.phases == (1, 2, 3)


def test_a_published_snapshot_never_changes(relay: Simulator) -> None:
    """The thread that answers D-Bus reads snapshots without a lock, so the reader must replace them, not edit them."""
    with reading(relay_settings(relay.port)) as reader:
        wait_for(lambda: reader.snapshot().relays[1].reading is not None)
        first = reader.snapshot()
        state = first.relays[1]
        wait_for(lambda: reader.snapshot().relays[1].reading is not state.reading)  # a newer reading came in
        assert first.relays[1] is state
        with pytest.raises(dataclasses.FrozenInstanceError):
            state.reachable = False  # type: ignore[misc]


def test_a_refused_passcode_then_the_right_one(locked_relay: Simulator, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="ion_venus_os")
    with reading(relay_settings(locked_relay.port, passcode="12345678")) as reader:
        wait_for(lambda: reader.snapshot().relays[1].reachable is True)
        locked_relay.control({"passcode": "87654321"})
        wait_for(lambda: reader.snapshot().relays[1].reachable is False)
        state = reader.snapshot().relays[1]
        assert state.reading is None  # no old measurements
        assert state.info is not None and state.info.serial_number == "SIM00001"  # but who the relay is stays
        time.sleep(1)  # a few more refused readings
        locked_relay.control({"passcode": "12345678"})
        wait_for(lambda: reader.snapshot().relays[1].reading is not None)
    label = "Relay 1 (Relay 1) at 127.0.0.1"
    assert warnings_from_the_driver(caplog) == [f"{label}: The device refused the passcode."]  # once, not each time
    assert f"{label}: answers again" in caplog.messages


def test_a_relay_that_is_still_starting(relay: Simulator, caplog: pytest.LogCaptureFixture) -> None:
    """A relay that powered up again answers 503 for a few seconds: no reading then, as when it doesn't answer, and
    one warning for however many readings fail."""
    caplog.set_level(logging.INFO, logger="ion_venus_os")
    with reading(relay_settings(relay.port)) as reader:
        wait_for(lambda: reader.snapshot().relays[1].reachable is True)
        relay.control({"not_ready": 9})  # ion-lan asks again 3 times in 3.5 s, so the reader fails twice or more
        wait_for(lambda: reader.snapshot().relays[1].reachable is False)
        state = reader.snapshot().relays[1]
        assert state.reading is None and state.info is not None
        wait_for(lambda: reader.snapshot().relays[1].reading is not None, timeout=30)
    label = "Relay 1 (Relay 1) at 127.0.0.1"
    starting = f"{label}: The relay is still starting, and has no readings until it has read its relays."
    assert warnings_from_the_driver(caplog) == [starting]
    assert f"{label}: answers again" in caplog.messages


def test_a_relay_that_stops_answering(relay: Simulator) -> None:
    with reading(relay_settings(relay.port)) as reader:
        wait_for(lambda: reader.snapshot().relays[1].reachable is True)
        relay.stop()
        wait_for(lambda: reader.snapshot().relays[1].reachable is False)
        state = reader.snapshot().relays[1]
        assert state.reading is None and state.info is not None


def test_relays_the_driver_cant_reach(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    not_a_certificate = tmp_path / "ca.pem"
    not_a_certificate.write_text("-----BEGIN CERTIFICATE-----\nnot a certificate\n-----END CERTIFICATE-----\n")
    nobody = relay_settings(closed_port(), 1)
    wrong_settings = RelayConfig(index=2, address="127.0.0.1", position=0, name="Relay 2", https=True,
                                 ca_cert=str(not_a_certificate))
    with reading(nobody, wrong_settings) as reader:
        wait_for(lambda: [reader.snapshot().relays[n].reachable for n in (1, 2)] == [False, False])
        assert reader.snapshot().relays[1].info is None
    warnings = warnings_from_the_driver(caplog)
    assert any(w.startswith("Relay 1 (Relay 1) at 127.0.0.1: ") for w in warnings)
    assert any(w.startswith("Relay 2 (Relay 2) at 127.0.0.1: ") for w in warnings)


def test_a_hanblue_without_a_meter_reading_yet(hanblue: Simulator) -> None:
    hanblue.control({"snapshot": {}})
    with reading(hanblues=(hanblue_settings(hanblue.port),)) as reader:
        wait_for(lambda: reader.snapshot().meters[1].reachable is False)
        assert reader.snapshot().meters[1].phases == ()
        hanblue.control({"snapshot": None})  # it has read the meter
        wait_for(lambda: reader.snapshot().meters[1].reachable is True)
        assert reader.snapshot().meters[1].phases == (1, 2, 3)
        hanblue.stop()
        wait_for(lambda: reader.snapshot().meters[1].reachable is False)
        state = reader.snapshot().meters[1]
        assert state.phases == (1, 2, 3) and state.reading is None  # the phases stay, for the service's paths


def test_stop_ends_the_thread(relay: Simulator) -> None:
    reader = Reader(Config(relays=(relay_settings(relay.port),), relay_interval=0.2))
    reader.start()
    wait_for(lambda: reader.snapshot().relays[1].reachable is True)
    started = time.monotonic()
    reader.stop()
    assert time.monotonic() - started < 2
    assert not [t for t in threading.enumerate() if t.name == "ion-venus-os reader" and t.is_alive()]

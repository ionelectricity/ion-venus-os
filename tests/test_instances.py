"""Device instances, from Victron's own localsettings on the test bus, as on a GX device."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .conftest import log_text


def test_each_device_gets_an_instance_of_its_own(bus: Any, localsettings: Path) -> None:
    from ion_venus_os.services import PREFERRED_INSTANCE, device_instance

    first = device_instance(bus, "ion_hanblue_AA_BB_CC_DD_EE_FF", "grid")
    second = device_instance(bus, "ion_hanblue_11_22_33_44_55_66", "grid")  # wants the same instance
    again = device_instance(bus, "ion_hanblue_AA_BB_CC_DD_EE_FF", "grid")  # after a restart: the one it had
    load = device_instance(bus, "ion_relay_SIM00001_1", "acload")  # each class counts on its own
    n = PREFERRED_INSTANCE
    assert (first, second, again, load) == (n, n + 1, n, n), log_text(localsettings)

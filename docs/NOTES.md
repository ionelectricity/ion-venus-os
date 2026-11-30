# Notes: 0.2.0, on ion-lan 0.2.0 (relay groups)

Branch `marathon/pip-npm-drivers`, from `main` at 01ee526 (0.1.0, on ion-lan 0.1.0). ion-lan 0.2.0 is its `marathon/pip-npm-drivers` branch at ae3e533.

## What changed and why

The relay firmware replaced its two build variants with relay groups: each channel is in one group (1 to 4), and a group's channels switch together. ion-lan 0.2.0 follows it and drops `RelayVariant`, `RelayInfo.variant`, `RelayReading.variant`, `RelayReading.neutral_current` and `ChannelReading.mode`, so 0.1.0 no longer imported. The driver now:

- **Configuration** (`config.py`): `loads = channels` (the default, as before: an AC load for each channel in `channels`) or `loads = groups` (an AC load for each relay group that exists). `channels` with `loads = groups` is an error naming the section. `phases` stays the phase of each of the four channels.
- **A group's load** (`paths.group_values`, `services.group_load`): `com.victronenergy.acload.ion_relay_N_group_G`, named "<name>, group G: channels 1, 2, 3" ("channel 4" for one). For each phase among its channels: their power, current and energy summed, the first one's voltage, summed active over summed apparent power as the power factor. The group's `/Ac/Power`, `/Ac/PowerFactor` (total active over total apparent) and energy in kWh, and its first channel's frequency. `/PhaseSetting` (1 to 3, as for a channel) only when all its channels are on one phase. Only paths of the wiki's grid/acload list, plus `/Ac/Frequency` as before (see below).
- **Regroups** (`driver.py`): each tick compares the groups of the latest reading with the services it has: it makes a service for a new group, takes off D-Bus the service of a group that is gone, and makes again, under the same name, the service of a group whose channels changed. One info line per regroup, and one per service taken off or published. The device instance is kept by localsettings for `ion_relay_<serial>_group_<G>`, so it stays per service name. While the relay doesn't answer, the group services stay and show "---".
- **`loads = channels`** keeps the services, names, paths and values of 0.1.0; groups change nothing there (a test regroups under it).
- **A relay that is still starting** (503, `DeviceNotReadyError`) is a cycle without a reading, like an unreachable relay ("---", `/Connected` 0), logged once in the driver's words.
- **`/FirmwareVersion`** is `RelayInfo.firmware_version` (the network firmware), invalid when the relay reports none ("" in ion-lan).
- **Signals**: PyGObject 3.48 with GLib 2.82 has `GLibUnix` without `signal_add`, which made the driver fail at start. It falls back to `GLib.unix_signal_add` and still prefers `GLibUnix.signal_add`.
- **A bug the end-to-end test found**: libdbus ends the process when a connection opened with `dbus.SessionBus()`/`SystemBus()` is disconnected, and closing one counts as soon as GLib's main loop sees it, because velib's `SettingsDevice` items keep the connection object alive (class-level `_tracked`). The driver exited with status 1 at the first regroup, and also whenever a service couldn't get its name (0.1.0 too: daemontools would restart it each time instead of the driver retrying). `services._close()` turns exit-on-disconnect off before closing a service's own connection; live connections keep it, so a dead system bus still restarts the driver. The in-process tests connect by address, where libdbus doesn't exit, which is why only the end-to-end test caught it.
- **Retries that clean up** (found by a behavioural review of the branch, whose report isn't in the repository): since a failed service no longer ends the driver, it retries at each tick. A service that couldn't get its name kept its exported paths, which kept it and its connection alive (the review measured about 47 kB a tick); it now takes them off. A relay's channel loads are made all or none, since loads left from a half-made set held their names and made every retry fail. A group's error is logged again when a regroup changes its channels.
- Version 0.2.0, `ion-lan>=0.2,<0.3` (also `release.py`'s default), archive `ion-venus-os-0.2.0.tar.gz`; still `Private :: Do Not Upload`.
- **From 0.1.0's configuration** (never deployed): a relay that was the three-phase variant needs `phases = L1 L2 L3 ...` and `loads = groups` now; its old service, `com.victronenergy.acload.ion_relay_N`, is gone, and its group's load gets a device instance of its own.

### Where this differs from the brief, and why

- **The groups come from each channel's `group`** (the relay's group map), not from `reading.groups`. ion-lan's data model says a reading taken during a regroup can lack a group that its channels are in; the channels' groups always cover all four channels, so a group's load doesn't vanish and come back for one reading. Both give the same groups otherwise.
- **`/Ac/Frequency`** isn't in the wiki's grid/acload list, but Victron's own energy meter driver (dbus-modbus-client's `victron_em.py`) publishes it for every role, and 0.1.0 already did; kept.
- **A group that draws nothing** has no power factor ("---"): 0 VA gives no ratio. A channel's load keeps the relay's own measured power factor, as in 0.1.0.
- **The README's Tests section** clone command changed too, not only Install's: it has to fetch ion-lan 0.2.

## How to test (no root, no D-Bus packages installed)

Amazon Linux 2023 has glib2 2.82.2 and dbus-libs 1.12.28 installed; the rest comes from its RPMs, unpacked into a folder. `/var` is read-only, so dnf needs folders of its own. `S` is any scratch folder, with ion-lan's `marathon/pip-npm-drivers` branch cloned as `$S/ion-lan`; run the rest from this repository's root.

```sh
S=/path/to/scratch; ROOT=$S/root; mkdir -p $ROOT $S/rpms $S/dnf
dnf repoquery -q --latest-limit 1 --setopt=logdir=$S/dnf --setopt=cachedir=$S/dnf/cache \
  --setopt=persistdir=$S/dnf/persist --location dbus-daemon dbus-common dbus-tools python3-dbus \
  python3-gobject-base gobject-introspection          # then curl -fsSLO each URL into $S/rpms
for r in $S/rpms/*.rpm; do rpm2archive "$r" && tar -xzf "$r.tgz" -C $ROOT; done
export LD_LIBRARY_PATH=$ROOT/usr/lib64 PATH=$ROOT/usr/bin:$PATH \
  GI_TYPELIB_PATH=$ROOT/usr/lib64/girepository-1.0:/usr/lib64/girepository-1.0  # GLib's typelibs come with glib2
/usr/bin/python3.9 -m venv .venv-py39                  # the Python those RPMs are built for; .venv-*/ is ignored
echo $ROOT/usr/lib64/python3.9/site-packages > .venv-py39/lib/python3.9/site-packages/venus-root.pth
.venv-py39/bin/pip install -e $S/ion-lan/python pytest lxml psutil
ION_LAN_SIMULATOR=$S/ion-lan/simulator/ion_sim.py .venv-py39/bin/python -m pytest -q -rs
```

python3-gobject-base 3.48.2 needs no `-noarch` package. The conftest finds dbus-daemon on `PATH` (it has no variable of its own for it). `-rs` lists any skipped test with its reason; none were skipped. For Python 3.12 or 3.14 without D-Bus, a venv from pyenv with the same `pip install` runs the rest. `ruff check .` lints.

## Status

Commits on the branch: 3efbd2a (configuration), 0403552 (group paths), ade9b36 (group services), a92fc19 (a relay that is starting), fcaf43c (following regroups), a748753 (signals), f0ab474 (the connection fix, and the end-to-end regroup test), f2730b7 (0.2.0), 47d4c17 (README), 91295ee (these notes), 2466439 and e53de2c (the review's fixes), then this update.

- Python 3.9.25 with dbus-daemon 1.12.28, dbus-python 1.2.18, PyGObject 3.48.2, GLib 2.82.2: **85 passed, none skipped**. 14 of them run on the private D-Bus bus: `test_bus` 1, `test_services` 7, `test_instances` 1, `test_driver` 3, `test_main` 2 (the driver as daemontools runs it, read with velib's DbusMonitor as systemcalc does, through a regroup; and a service name that another program holds). They use Victron's localsettings for the device instances and ion-lan's simulator. One more needs dbus-python but no bus.
- Python 3.12.13 and 3.14.4: 70 passed, those 15 skipped, each saying why. The install tests build the bundle with Python 3.12's pip, as for a GX device.
- `ruff check .` (0.17.2): clean.

## Tested

- Both `loads` modes against the simulated relay: a three-channel group on L1, L2 and L3 as one three-phase load, single-phase groups with `/PhaseSetting`, two regroups (services made, made again and taken off, device instances 50, 51, 52 kept per group), stale readings, a restart (503) and an outage ("---"), and per-channel loads that ignore regroups.
- Failures: a service name another program holds (logged once, retried until free, nothing left behind), half-made channel loads, and a group that fails across a regroup.
- The HANblue's grid meter and the install bundle, unchanged in behaviour.

## Not tested

- A GX device, a Venus OS image, its GUI or VRM. Venus OS's own Python 3.12, dbus-python and PyGObject weren't available: the D-Bus tests ran on Python 3.9 only.
- A real relay or HANblue, and the relay firmware with relay groups: only ion-lan's simulator, which imitates it.
- macOS and Debian, where 0.1.0's tests ran.

## Open for Gustavo

- **The relay firmware** needs its relay-group PRs #86 to #90 merged, and released, before relays in the field speak what ion-lan 0.2 and this driver expect.
- **Where the repositories live.** They are in ion-intelligent-electricity, not ionelectricity, and both are private. The README's clone commands now point at ion-intelligent-electricity (ion-lan on its `marathon/pip-npm-drivers` branch); the README's link to ion-lan in its first paragraph and `pyproject.toml`'s Homepage still say ionelectricity, and ion-lan's own READMEs do too. Which is the public home? Installers can't clone private repositories.
- **Product ID**: still 0xFFFF, since Victron's list has no iON products. Ask Victron for IDs?
- **`phases` with `loads = groups`** defaults to L1 for every channel, as before. Right for a single-phase installation, but a three-phase group configured without `phases` shows as one L1 load with its currents added up. Require `phases` with `loads = groups`, or warn?
- **To confirm, from the brief**: on a phase with two channels of one group, the current is the sum of their RMS currents. That is right for loads that draw in step, but more than flows in a shared conductor when, say, a consumer and an exporting inverter share the phase: their currents add up while their powers net out. The same goes for the energy counters, which add each channel's import and export.
- **To confirm, my choices**: device instances are kept per group number, so after a regroup group 1's load keeps its instance (and VRM history) with other channels; a regroup logs one info line plus one per service taken off or published; the groups come from the channels' groups (above).
- **Possible follow-up, not done**: ion-lan 0.2.0 reports each HANblue phase's power factor; the grid meter could publish `/Ac/L1/PowerFactor` to `/Ac/L3/PowerFactor`, which the wiki lists for grid meters.
- **velib, worth reporting to Victron**: `VeDbusSettingItem` keeps every item in one class-level dict keyed by path, with its signal receivers on the first connection only, so a closed connection stays alive (the root of the bug above); and `_items_changed_handler` uses `self` in a staticmethod (from 0.1.0's notes).
- Still open from 0.1.0: switching through Venus OS's switch services, AGPL-3.0 or MIT, ion-lan on PyPI, and where installers get the CA file and client certificates (`TODO(sampaio96)` in the README).

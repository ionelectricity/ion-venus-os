# Notes: 0.3.0 (December 2026)

Work notes of the December marathon, unit `open-github-issues/integration-ion-venus-os` (sub-agent venus-os of kiro-web kiro-agent "December marathon 3b7c5538"), branch `marathon/integration-ion-venus-os`, from `main` at 3720adc (0.2.0). The user-facing description is the [README](../README.md); its "From 0.2.0" section lists what changes for a 0.2.0 configuration.

## What changed

- **ion-lan 0.3.0 from [ion-lan-python](https://github.com/ionelectricity/ion-lan-python).** The archived ion-lan repository was split on 2026-12-29. 0.3.0 is ion-lan-python#3 (branch `marathon/open-github-issues-lan-drivers-product-names`, 088fde0), stacked on #2 and #1 and not merged yet; its `CHANGELOG.md` has the 0.2 to 0.3 table. `ion-lan>=0.3,<0.4` in `pyproject.toml` and as `release.py`'s default. The README's install and test steps clone that branch (the tests with `--recurse-submodules`, for the simulator of [ion-lan-simulator](https://github.com/ionelectricity/ion-lan-simulator) at 9245318, whose simulator is that of its `main`, 99cd1de) and say to drop `-b` once #3 is merged.
- **The 0.3 API** (ion-lan#7: channels and relay groups are named by id, never numbered). Readings hold mappings keyed by `Channel` and `Group`, so `group_channels()` walks `reading.channels` by id and the driver keys its group services by `Group`; no 0.2 idioms are left (`reading.channels[0]`, `channel.channel == 1`, tuples of groups).
- **Ids in the driver's own surface**, since ion-lan#7 covers every public interface of a driver:
  - Configuration: `channels = channel1 channel2` and `phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1` (a positional list of four is what ion-lan#7 rules out). Ids are case-insensitive, like `position`, `loads` and `https`. A number (`channels = 1 2`, `channel_3`, `phases = 1:L1 ...`) and 0.2.0's positional `phases = L1 L2 L3 L1` stop the driver with the line to write instead, converted from what was written. `RelayConfig` itself takes ids and refuses numbers (`ChannelError`) and 0.2's tuple of phases (`TypeError`).
  - D-Bus service names: `com.victronenergy.acload.ion_relay_N_channel2` (was `..._N_2`) and `com.victronenergy.acload.ion_relay_N_group1` (was `..._N_group_1`); the grid meter's `ion_hanblue_N` is unchanged.
  - localsettings keys, which hold the device instances: `ion_relay_<serial>_channel2` and `ion_relay_<serial>_group1` (were `_2` and `_group_1`).
  - Custom names "Workshop, channel2" and "Workshop, group1: channel1, channel2, channel3"; log lines such as "the relay groups changed from group1 (channel1, channel2, channel3) and group2 (channel4) to ...".
- **Kept as numbers**, because they aren't channels or groups or aren't the driver's: Victron's paths (`/Ac/L1/Power` and the rest are phases), `/PhaseSetting` 1 to 3, `/Position` 0 or 1, the N of `[relay N]` and `[hanblue N]` (the installer's number for a device, part of the service name), and the phases L1 to L3, which ion-lan keeps numbered too. The simulator's test interface (`--groups 1,1,1,2`, `{"groups": [1, 2, 2, 3]}`) speaks the relay's own numbers; the tests use it as it is.
- **Product names** (BRANDS.md, December 2026): `/ProductName` is "iON 4-Circuit Smart Relay" (was "iON Smart Relay") and "HANblue®" (was "iON HANblue"); a relay without `name` is "iON Circuits N"; the package description, `--help`, the README, the example configuration and log lines say iON Circuits and HANblue® ("HANblue® 1 (Main meter) at ...", "started for 2 relays and 1 HANblue®", "2 HANblue® meter readers" rather than a plural of the name).
- **Version 0.3.0**: the configuration and the service names break, and the driver needs ion-lan 0.3; its minor version follows ion-lan's, as 0.1.0 and 0.2.0 did. Still `Private :: Do Not Upload`.
- **The install test** builds the archive with the ion-lan the tests run with: the folder pip installed it from, which pip records in `direct_url.json` (PEP 610). It used to take the folder next to the simulator, a layout of the archived repository that the split ended. It no longer needs `ION_LAN_SIMULATOR`, and skips, saying why, when ion-lan didn't come from a folder.

## How to test

The 0.2.0 recipe below still works for Python 3.9 with the distribution's packages; only the ion-lan paths change. New here: the D-Bus tests also run on Python 3.12, the GX device's version, with dbus-python and PyGObject built by pip. Amazon Linux 2023 has glib2-devel 2.82.2 (with `girepository-2.0`), dbus-libs 1.12.28 and gcc 11.5.0 installed; dbus-daemon and dbus-devel come from their RPMs, unpacked into a folder as below. Run from this repository's root, with ion-lan-python cloned next to it:

```sh
git clone -b marathon/open-github-issues-lan-drivers-product-names --recurse-submodules https://github.com/ionelectricity/ion-lan-python.git ../ion-lan-python
S=/path/to/scratch; ROOT=$S/root   # dbus-daemon, dbus-common, dbus-tools and dbus-devel unpacked into $ROOT, as below
mkdir -p $ROOT/pc && sed -e "s|^original_prefix=/usr|original_prefix=$ROOT/usr|; s|^exec_prefix=/usr|exec_prefix=$ROOT/usr|" \
  -e "s|^libdir=/usr/lib64|libdir=$ROOT/usr/lib64|; s|^includedir=/usr/include|includedir=$ROOT/usr/include|" \
  $ROOT/usr/lib64/pkgconfig/dbus-1.pc > $ROOT/pc/dbus-1.pc
ln -s /usr/lib64/libdbus-1.so.3.19.17 $ROOT/usr/lib64/   # dbus-devel's libdbus-1.so points at it
python3.12 -m venv .venv-py312 && .venv-py312/bin/pip install meson meson-python ninja patchelf
PATH=$PWD/.venv-py312/bin:$PATH PKG_CONFIG_PATH=$ROOT/pc .venv-py312/bin/pip install --no-build-isolation dbus-python
PATH=$PWD/.venv-py312/bin:$PATH .venv-py312/bin/pip install --no-build-isolation --no-deps \
  -Csetup-args=-Dpycairo=disabled PyGObject             # pycairo would need cairo-devel; the driver doesn't use it
.venv-py312/bin/pip install -e '.[test]' ../ion-lan-python ruff
PATH=$ROOT/usr/bin:$PATH ION_LAN_SIMULATOR=../ion-lan-python/ion-lan-simulator/simulator/ion_sim.py \
  .venv-py312/bin/python -m pytest -q -rs
```

For Python 3.9, follow the 0.2.0 recipe with `pip install -e ../ion-lan-python pytest lxml psutil` and `ION_LAN_SIMULATOR=../ion-lan-python/ion-lan-simulator/simulator/ion_sim.py`.

## Last run (2026-12-31)

| Python | D-Bus | Before (`main`, 0.2.0 on ion-lan 0.2.0) | After (0.3.0 on ion-lan 0.3.0) |
| --- | --- | --- | --- |
| 3.12.13 | dbus-python 1.5.1, PyGObject 3.58.2 (built by pip), GLib 2.82.2, dbus-daemon 1.12.28 | 85 passed, none skipped | **101 passed, none skipped** |
| 3.9.25 | dbus-python 1.2.18, PyGObject 3.48.2 (RPMs), GLib 2.82.2, dbus-daemon 1.12.28 | 85 passed, none skipped | **101 passed, none skipped** |

The "before" runs used the archived ion-lan's `main` (da4e35d, ion-lan 0.2.0, with its simulator). The 16 new tests are the configuration's ids: numbers and 0.2.0's phases refused with the line to write (never a line that would be refused in turn, such as `channel2 channel2` for `2 channel2`), wrong, missing and repeated ids, and `RelayConfig` refusing numbers and 0.2's tuple. The regroup test against the simulator also goes to group1 and group3, with no group2 between them: group3 gets back the device instance it had. pytest 9.2.0 (8.4.2 on 3.9), lxml 6.2.1, psutil 7.2.2; `ruff check .` (0.17.8) is clean. The install tests ran `release.py` on Python 3.12.13 and 3.9.25, each archive with ion-lan 0.3.0.

## Not tested

- A GX device, a Venus OS image, its GUI or VRM, and a real relay or HANblue®: only ion-lan's simulator, as for 0.2.0. Python 3.12 now runs the D-Bus tests, but with PyGObject 3.58 and dbus-python 1.5, not Venus OS's own builds.
- macOS and Debian.

## Open for Gonçalo

- **The format of `phases`.** `phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1` replaces the positional `L1 L2 L3 L1`, which ion-lan#7's "no 4-element arrays" rules out; all four channels are still required. Other forms would be four options (`channel1_phase = L1`) or `phases` that may leave channels out (then on L1). Say if you prefer one.
- **New D-Bus service names and settings keys** (services `ion_relay_N_channel2` and `ion_relay_N_group1`, settings keys `ion_relay_<serial>_channel2` and `ion_relay_<serial>_group1`): a GX device that ran 0.2.0 would get new device instances, and new devices in VRM, for the relays' loads. Fine while nobody runs the driver; say if 0.2.0's names should stay.
- **Longer custom names.** "Heat pump, group1: channel1, channel2, channel3" has 47 characters, 11 more than 0.2.0's "Heat pump, group 1: channels 1, 2, 3", for the GX device's screens and VRM to show.
- **`/ProductName`**: "iON 4-Circuit Smart Relay" (the full name, as Victron's own devices show theirs) and "HANblue®" (BRANDS.md's name; 0.2.0 said "iON HANblue"). Confirm, or choose "iON Circuits" and "iON HANblue®".
- **Ids are case-insensitive in `config.ini`** (`Channel1` is `channel1`), like `position`, `loads` and `https` there, while ion-lan's API refuses `"Channel1"`.
- **ion-lan-python#3** (with #2 and #1) has to be merged before this PR; then the README's two clone commands drop `-b marathon/open-github-issues-lan-drivers-product-names`.
- **Answered from 0.2.0**: the repositories' home is `ionelectricity` and they are public; every link and clone command says so now.
- Still open from 0.2.0 (below): Victron product IDs, `phases` with `loads = groups` defaulting to L1, the summed currents of channels that share a phase, the HANblue®'s per-phase power factor, velib's issues to report, switching, AGPL-3.0 or MIT, PyPI, and where installers get the CA file and client certificates.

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

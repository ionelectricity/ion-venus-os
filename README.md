# iON devices on Venus OS

A driver for Victron's Venus OS that shows iON Circuits (the iON 4-Circuit Smart Relay) and the HANblue® meter reader on a GX device, such as a Cerbo GX. It runs on the GX device and reads the devices over the local network with ion-lan, the Python package from [ion-lan-python](https://github.com/ionelectricity/ion-lan-python). It publishes their readings on the GX device's D-Bus with Victron's [velib_python](https://github.com/victronenergy/velib_python), as Victron's own drivers do. The Venus OS screens and the VRM portal then show the HANblue® as a grid meter, and the relay's channels or its relay groups as AC loads.

It needs neither Node-RED nor MQTT. It is read only, so Venus OS can't switch the relay.

## What Venus OS shows

- **A HANblue®** is a grid meter, `com.victronenergy.grid.ion_hanblue_N`. It shows the power, the power factor, the frequency, and the voltage, current and power of each phase the meter reports. Energy bought and sold appears in kWh, from the meter's own counters.
- **A relay** is AC loads, in one of two ways, which its `loads` option chooses:
  - `loads = channels`, the default: an AC load for each channel you publish, such as `com.victronenergy.acload.ion_relay_N_channel2` for channel2, on the phase you set for that channel, named such as "Workshop, channel2". Each one shows its power, voltage, current, power factor, frequency and energy.
  - `loads = groups`: an AC load for each of the relay's groups, such as `com.victronenergy.acload.ion_relay_N_group1` for group1, with all of the group's channels, named such as "Workshop, group1: channel1, channel2, channel3". The next section says what it shows.

N is the number in the device's section of the configuration. The channels are `channel1` to `channel4` and the relay groups `group1` to `group4`: the driver names them by these ids, as ion-lan does, never by a number alone. Each service also has the paths every Venus OS device has: the product name, the name you gave the device, its serial number (the HANblue®'s device ID), the relay's firmware version, the device instance, and whether the device answers. Venus OS shows "---" for a value the device doesn't report. It also shows "---" for every value while the device doesn't answer or is still starting, and while the relay's measurements are more than 30 seconds old, so it never passes off an old reading as a new one.

### Relay groups

The relay switches its channels in relay groups: each channel is in one group, and the channels of a group switch together. The installer sets the groups up with the iON app or the relay's own web page; as the relay leaves the factory, each channel is a group of its own. With `loads = groups`, Venus OS shows each group as one AC load:

- On each phase that the group's channels are on, it shows their power, current and energy added up, and the voltage of the first of them. Its power factor there is their active power over their apparent power. For the whole group, it shows the power, power factor and energy of all its channels, and the frequency of its first channel.
- A group whose channels are all on one phase is a single-phase load on that phase, as a channel's load is.
- A group whose channels are on L1, L2 and L3 is one three-phase load.

So for a three-phase load wired through channel1, channel2 and channel3, which the installer put in one relay group, give the channels' phases and choose `loads = groups`:

```ini
[relay 2]
name = Heat pump
address = 192.168.1.51
position = output
phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1
loads = groups
```

If the installer put channel1 to channel3 in group1 and left channel4 in a group of its own, group4, Venus OS shows "Heat pump, group1: channel1, channel2, channel3" on L1, L2 and L3, and "Heat pump, group4: channel4" on L1.

When an installer changes the groups while the driver runs, the driver follows: a new group gets an AC load, the load of a group that is gone disappears, and a group whose channels changed is published again with its new channels. Each group keeps its device instance. A group that appears or disappears shows at the driver's next reading of the relay; a channel that moves between two groups that both stay shows within about a minute, since ion-lan reads the relay's groups again every minute.

With `loads = channels`, the groups change nothing: each channel you publish stays an AC load of its own, whatever group it is in.

### The grid meter and ESS

Venus OS uses one grid meter: the one with the lowest device instance. The driver asks for instances from 50 up, above the ones Victron's own energy meters get. So where a Victron energy meter already measures the grid, Venus OS keeps using it, and the HANblue® shows as a second grid meter with the utility meter's own counters.

Where the HANblue® is the only grid meter, Venus OS uses it for its overview and for VRM, and ESS steers the inverter by its power. The HANblue® reads the utility meter every 60 seconds unless it was set otherwise, and at most every 10 seconds; the driver reads the HANblue® every 15 seconds by default (`hanblue_interval`). ESS would then see a change in consumption up to a meter reading plus a driver reading after it happens. Where ESS has to follow consumption closely, keep a Victron energy meter as the grid meter.

## Requirements

- A GX device whose Venus OS has Python 3.12, which Venus OS releases built on Yocto 5.0 (scarthgap) have. On the GX device, `python3 --version` tells you. dbus-python and PyGObject, which the driver also needs, come with every Venus OS.
- Root access to the GX device over SSH. Victron's page [Venus OS: Root Access](https://www.victronenergy.com/live/ccgx:root_access) explains how to turn it on.
- Relays and HANblue® meter readers on the GX device's network, at fixed IP addresses. Names that end in `.local` don't resolve on every network.
- Relays with the relay firmware that has relay groups, which ion-lan 0.3 is written for.
- A computer with Python 3.12 and git, to build the files that go on the GX device.

## Install

1. On the computer, build the archive. Neither ion-lan nor this driver is on PyPI yet, so both come from their repositories. ion-lan 0.3, which this driver needs, is [ion-lan-python#3](https://github.com/ionelectricity/ion-lan-python/pull/3), which isn't merged yet, so clone its branch; once it is merged, leave out `-b marathon/open-github-issues-lan-drivers-product-names`:

   ```bash
   git clone -b marathon/open-github-issues-lan-drivers-product-names https://github.com/ionelectricity/ion-lan-python.git
   git clone https://github.com/ionelectricity/ion-venus-os.git
   cd ion-venus-os
   python3.12 -m venv .venv
   .venv/bin/python release.py --ion-lan ../ion-lan-python
   ```

   pip chooses the libraries for the Python that runs `release.py`, so it has to be Python 3.12, like the GX device's. The archive is `dist/ion-venus-os-0.3.0.tar.gz`. It holds the driver, velib_python, ion-lan and the libraries ion-lan uses, all in pure Python.

2. Copy the archive to the GX device and unpack it in `/data`, which keeps its files through firmware updates. Use your GX device's address instead of 192.168.1.10:

   ```bash
   scp dist/ion-venus-os-0.3.0.tar.gz root@192.168.1.10:/data/
   ssh root@192.168.1.10
   cd /data && tar -xzf ion-venus-os-0.3.0.tar.gz && rm ion-venus-os-0.3.0.tar.gz
   ```

3. On the GX device, write the configuration, starting from the example, which describes every option:

   ```bash
   cp /data/ion-venus-os/config.example.ini /data/ion-venus-os/config.ini
   vi /data/ion-venus-os/config.ini
   ```

4. Install the driver:

   ```bash
   /data/ion-venus-os/install.sh
   ```

   The script checks the configuration and makes it readable only by root, since it can hold the relays' passcodes. It then links the driver into `/service`, where Venus OS's daemontools starts it within a few seconds and restarts it if it stops. It also adds a line to `/data/rc.local` that links it again at every boot, since Venus OS rebuilds `/service` then. Running it again changes nothing.

To update the driver, unpack a newer archive in `/data` the same way: it keeps your `config.ini`. Then restart the driver with `svc -t /service/ion-venus-os`. A configuration written for 0.2.0 needs the changes in [From 0.2.0](#from-020) first: until then, the driver logs the line to write and tries again every minute. Restart it the same way after you change the configuration.

## Configure

The configuration is `/data/ion-venus-os/config.ini`, with a section for each device:

```ini
[relay 1]
name = Workshop
address = 192.168.1.50
position = input
phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1

[hanblue 1]
name = Main meter
address = 192.168.1.60
```

The number in `[relay N]` and `[hanblue N]`, from 1 to 65535, is part of the device's service name on D-Bus. Keep each device's number when you add or remove others, and don't give a removed device's number to another one.

A `[relay N]` section takes these options:

| Option | Meaning |
| --- | --- |
| `address` | The relay's IP address. |
| `position` | Where the relay's loads are: `input` when they are on the AC input side of the Victron inverter or charger, `output` when they are on its AC output. The driver can't tell, so this option has no default. |
| `name` | The name Venus OS shows, such as "Workshop, channel2" for a channel, or "Workshop, group1: channel1, channel2, channel3" for a relay group. Without it, "iON Circuits N". |
| `phases` | The phase each of the four channels is on, L1, L2 or L3, by channel id: `channel1:L1 channel2:L2 channel3:L3 channel4:L1`. All four are on L1 by default. |
| `loads` | What Venus OS shows: `channels`, the default, an AC load for each channel in `channels`; or `groups`, an AC load for each relay group, with all of its channels. |
| `channels` | With `loads = channels`: the channels to show, by id, such as `channel1 channel2`. All four by default. It doesn't go with `loads = groups`. |
| `port` | The port, when the relay doesn't use the usual one. |
| `https` | `auto`, the default, uses HTTPS, or plain HTTP when nothing answers on the HTTPS port. `on` uses HTTPS only, and `off` plain HTTP only. A certificate the driver can't trust is an error, never a reason to try plain HTTP. |
| `passcode` | The relay's passcode, if it has one. |
| `ca_cert` | A file with the certificate authority that signed the relay's HTTPS certificate. |
| `verify` | `no` skips the check of the relay's HTTPS certificate, so that anyone on the network could pose as the relay. Use it only to try things out. The default is `yes`. |
| `client_cert` and `client_key` | A client certificate and its key, for a relay that only accepts clients with a certificate. |

<!-- TODO(sampaio96): say where installers get the CA file and client certificates. -->

A `[hanblue N]` section takes `address`, `name` and `port`, which work the same way; without a name, Venus OS shows "HANblue®". An optional `[driver]` section sets how often the driver reads the devices:

| Option | Meaning |
| --- | --- |
| `relay_interval` | Seconds between readings of each relay: 5 by default, and at least 3, how often the relay refreshes its measurements. |
| `hanblue_interval` | Seconds between readings of each HANblue®: 15 by default, and at least 10, since the HANblue® reads the meter at most that often. |

A mistake in the file, such as an unknown option, stops the driver with a message in its log that names the section and the option. The driver then tries again a minute later. A channel given by its number, such as `channels = 1 2`, is such a mistake, and so is 0.2.0's `phases = L1 L2 L3 L1`: the message gives the line to write instead. To check the file yourself:

```bash
PYTHONPATH=/data/ion-venus-os python3 -m ion_venus_os --check /data/ion-venus-os/config.ini
```

## Device instances

Venus OS and VRM tell devices of one kind apart by their device instance. The driver asks Venus OS's settings for one for each of its services, from 50 up. The instance is kept for the relay's serial number and the channel or the relay group, or for the HANblue®'s device ID, so a device keeps its instance when its address changes, and a relay group keeps its instance when its channels change. If you change an instance in the Venus OS settings, restart the driver for it to take effect: `svc -t /service/ion-venus-os`.

## Logs

The driver's log is in `/var/log/ion-venus-os`. To follow it, with readable times:

```bash
tail -F /var/log/ion-venus-os/current | tai64nlocal
```

It logs when it starts, how many relays and HANblue® meter readers it reads, and each service it publishes with its device instance. With `loads = groups`, it also logs each change of a relay's groups once, with each service it takes off D-Bus or publishes for it. A device that doesn't answer, a relay that is still starting, and a device that refuses the passcode or the certificate are logged once, and again only when the problem changes. A message says when the device answers again. For more detail, add `--log-level debug` after `python3 -m ion_venus_os` on the last line of `/data/ion-venus-os/service/run`, then restart the driver.

## What it leaves out

- **Switching.** The services are read only, so neither Venus OS nor VRM can switch the relay groups or change their modes. The ion-lan package can.
- **The relay groups' states and modes.** Venus OS's AC loads have no paths for whether a group is on, or for what drives it.
- **The relay's events and harmonics.** Venus OS has no paths for voltage dips, swells and interruptions, or for harmonic distortion.
- **The HANblue®'s other values.** Venus OS's grid meter has no paths for reactive power and energy, tariff counters, the neutral current, or whether the meter lets power through.

## From 0.2.0

Version 0.3.0 runs on ion-lan 0.3, which names channels and relay groups by id. The driver does the same, so a configuration and the services of 0.2.0 change:

| 0.2.0 | 0.3.0 |
| --- | --- |
| `channels = 1 2` | `channels = channel1 channel2` |
| `phases = L1 L2 L3 L1` | `phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1` |
| `com.victronenergy.acload.ion_relay_N_2`, "Workshop, channel 2" | `com.victronenergy.acload.ion_relay_N_channel2`, "Workshop, channel2" |
| `com.victronenergy.acload.ion_relay_N_group_1`, "Workshop, group 1: channels 1, 2, 3" | `com.victronenergy.acload.ion_relay_N_group1`, "Workshop, group1: channel1, channel2, channel3" |
| "iON Smart Relay N" without a `name`; product "iON Smart Relay" | "iON Circuits N"; product "iON 4-Circuit Smart Relay" |
| product "iON HANblue" | product "HANblue®" |

Venus OS's settings keep each load's device instance under a key that changed too (`ion_relay_<serial>_channel2` instead of `ion_relay_<serial>_2`, `ion_relay_<serial>_group1` instead of `ion_relay_<serial>_group_1`), so the relays' loads get new device instances, after the ones 0.2.0's keys still hold. The HANblue®'s grid meter keeps its service and its instance.

## Uninstall

```bash
/data/ion-venus-os/uninstall.sh
```

This stops the driver and keeps it from starting at boot. The folder stays, with your configuration; delete it with `rm -r /data/ion-venus-os` if you don't need it anymore.

## Tests

The tests run the driver against the simulated devices of [ion-lan-simulator](https://github.com/ionelectricity/ion-lan-simulator), which ion-lan-python has as a git submodule. They run on a D-Bus bus of their own, with Victron's localsettings (in `tests/localsettings`) handing out the device instances, and read the services the way Venus OS does. They need Python 3.9 or newer, dbus-daemon, dbus-python and PyGObject, besides what pip installs.

On Debian or Ubuntu, take D-Bus from the distribution:

```bash
sudo apt install dbus python3-dbus python3-gi
git clone -b marathon/open-github-issues-lan-drivers-product-names --recurse-submodules https://github.com/ionelectricity/ion-lan-python.git ../ion-lan-python
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e '.[test]' ../ion-lan-python
ION_LAN_SIMULATOR=../ion-lan-python/ion-lan-simulator/simulator/ion_sim.py .venv/bin/python -m pytest
```

As for the install, the branch is ion-lan-python#3's until it is merged; then leave out `-b marathon/open-github-issues-lan-drivers-product-names`.

On macOS, with Homebrew's `dbus` and `glib`, pip builds dbus-python and PyGObject. PyGObject then finds GLib's libraries only with `DYLD_FALLBACK_LIBRARY_PATH`:

```bash
.venv/bin/pip install -e '.[test]' ../ion-lan-python dbus-python PyGObject
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib ION_LAN_SIMULATOR=../ion-lan-python/ion-lan-simulator/simulator/ion_sim.py .venv/bin/python -m pytest
```

A test that lacks what it needs is skipped and says why. Without `ION_LAN_SIMULATOR`, only the tests that need no device run. The install tests give `release.py` the ion-lan that the tests run with, so they run only when pip installed ion-lan from a folder, as above. Where D-Bus can't be installed, [docs/NOTES.md](docs/NOTES.md) shows how the tests ran with the distribution's packages unpacked into a folder.

Version 0.3.0's 101 tests pass, none skipped, on Amazon Linux 2023 with dbus-daemon 1.12.28 and GLib 2.82.2: on Python 3.12.13 (the GX device has Python 3.12) with dbus-python 1.5.1 and PyGObject 3.58.2, and on Python 3.9.25 with dbus-python 1.2.18 and PyGObject 3.48.2. Version 0.1.0's passed on macOS; 0.2.0's and 0.3.0's haven't run there. The driver hasn't been tried on a GX device or with a real relay or HANblue® yet.

## Licence

[GNU Affero General Public License v3.0](LICENSE). Victron Energy's velib_python, in `ext/velib_python`, and localsettings, in `tests/localsettings`, keep their MIT licence, in the `LICENSE` file of each folder.

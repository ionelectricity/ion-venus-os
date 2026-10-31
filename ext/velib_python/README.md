# velib_python

These files are copied unchanged from Victron Energy's [velib_python](https://github.com/victronenergy/velib_python), commit 3368c073d92a7fd9d715228ee22ce1e72edeaa90 (22 September 2026), under its MIT licence in `LICENSE`. Victron's own Venus OS services and most community drivers publish on D-Bus with this library.

- `vedbus.py`: `VeDbusService`, which publishes a service and its paths, and `VeDbusItemImport`, which reads one path.
- `ve_utils.py`: helpers that `vedbus.py` uses, among them the conversion between Python values and D-Bus values.
- `settingsdevice.py`: `SettingsDevice`, which adds settings to Venus OS's localsettings and reads them back. The driver uses it for its device instances.
- `dbusmonitor.py`: `DbusMonitor`, which follows services the way Venus OS's systemcalc does. Only the tests use it.

To update them, copy the same files from a newer commit and change the commit above.

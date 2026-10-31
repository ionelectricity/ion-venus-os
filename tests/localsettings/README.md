# localsettings

`localsettings.py` and `migrate.py` are copied unchanged from Victron Energy's [localsettings](https://github.com/victronenergy/localsettings), commit c0b65b322a73bff107ced04ab0fd3b2c3fb78368 (16 October 2026), under its MIT licence in `LICENSE`. On a GX device this is the service `com.victronenergy.settings`, which stores Venus OS's settings and hands out device instances.

Only the tests use it. They run it on their private D-Bus bus with its settings file in a temporary folder, so that the driver asks for its device instances exactly as it does on a GX device. It needs lxml and psutil, besides dbus-python and PyGObject.

At start-up it calls `check_security()` in `migrate.py`, which only acts on Venus OS's own files and commands (`/data/conf/vncpassword.txt`, `ve-is-passwd-set-by-default`). Elsewhere the command isn't found, and the function logs "check_security: failed" and changes nothing.

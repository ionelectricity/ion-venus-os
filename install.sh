#!/bin/sh
# Install the driver on a GX device. Put this folder at /data/ion-venus-os, write config.ini, then run this script.
# daemontools then starts the driver within a few seconds and keeps it running, and a line in /data/rc.local links
# it again at every boot, since Venus OS rebuilds /service then.
#
# ROOT is for the tests only, which install into a folder of their own.
set -eu
NAME=ion-venus-os
DIR="${ROOT:-}/data/$NAME"
SERVICE="${ROOT:-}/service/$NAME"
RC="${ROOT:-}/data/rc.local"
LINK="ln -sfn $DIR/service $SERVICE"

here=$(cd "$(dirname "$0")" && pwd -P)
if [ "$here" != "$(cd "$DIR" 2>/dev/null && pwd -P)" ]; then
    echo "Put this folder at $DIR first: /data is what survives a firmware update." >&2
    exit 1
fi
if [ ! -f "$DIR/config.ini" ]; then
    echo "Write $DIR/config.ini first. config.example.ini shows every option." >&2
    exit 1
fi
PYTHONPATH="$DIR/lib:$DIR:$DIR/ext/velib_python" python3 -m ion_venus_os --check "$DIR/config.ini"

chmod 755 "$DIR/service/run" "$DIR/service/log/run" "$DIR/uninstall.sh"
chmod 600 "$DIR/config.ini"  # it can hold the relays' passcodes
ln -sfn "$DIR/service" "$SERVICE"
if [ ! -f "$RC" ]; then
    printf '#!/bin/sh\n' > "$RC"
    chmod 755 "$RC"
fi
grep -qxF "$LINK" "$RC" || printf '%s\n' "$LINK" >> "$RC"
echo "Installed. daemontools starts the driver within a few seconds; its log is /var/log/$NAME/current."

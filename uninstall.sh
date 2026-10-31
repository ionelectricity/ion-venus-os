#!/bin/sh
# Stop the driver, and keep it from starting at boot. The folder, with its configuration, stays: delete it by hand.
#
# ROOT is for the tests only, which install into a folder of their own.
set -eu
NAME=ion-venus-os
DIR="${ROOT:-}/data/$NAME"
SERVICE="${ROOT:-}/service/$NAME"
RC="${ROOT:-}/data/rc.local"
LINK="ln -sfn $DIR/service $SERVICE"

if [ -f "$RC" ]; then
    grep -vxF "$LINK" "$RC" > "$RC.new" || true  # grep fails when no line is left
    cat "$RC.new" > "$RC"  # rather than mv, which would lose rc.local's mode
    rm "$RC.new"
fi
if [ -L "$SERVICE" ]; then
    if command -v svc > /dev/null; then
        svc -dx "$SERVICE" "$SERVICE/log"  # stop the driver and its log, and their supervisors
    fi
    rm "$SERVICE"
fi
echo "Uninstalled: the driver has stopped and won't start at boot. Delete $DIR to remove it."

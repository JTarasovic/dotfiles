#!/bin/sh
#
# Print the directory that contains the hwmonN folder for a sensor chip, for
# waybar's temperature "hwmon-path-abs" (hwmonN numbering isn't stable across
# boots; the device path is).
#
# usage: hwmon-dir.sh NAME [DEVICE_PATH_SUBSTRING]
#   NAME is matched as a prefix of the hwmon "name" file (iwlwifi_1 -> iwlwifi).

name=$1
match=${2:-}

for h in /sys/class/hwmon/hwmon*; do
    [ -r "$h/name" ] || continue
    case "$(cat "$h/name")" in
        "$name"*) ;;
        *) continue ;;
    esac
    real=$(readlink -f "$h")
    case "$real" in
        *"$match"*)
            dirname "$real"
            exit 0
            ;;
    esac
done

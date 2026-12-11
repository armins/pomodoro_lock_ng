#!/usr/bin/env bash
set -e

WORK_MIN="${1-25}"
BREAK_MIN="${2-5}"
cd -- "$(dirname -- "$(realpath -- "$0")")"
config_file=config.ini
updated=$(mktemp -- "$config_file.XXXXXX")
trap 'rm -f -- "$updated"' EXIT

python3 -B - "$config_file" "$WORK_MIN" "$BREAK_MIN" > "$updated" <<'PY'
import configparser
import sys
from pomodoro_lock import duration_seconds, ensure_config

path, work, rest = sys.argv[1:]
ensure_config()
config = configparser.ConfigParser(interpolation=None)
with open(path, encoding="utf-8") as source:
    config.read_file(source)

for key, minutes in (("awaketime", work), ("sleeptime", rest)):
    try:
        duration_seconds(key, minutes)
    except ValueError as exc:
        sys.exit(str(exc))
    config["pomodoro_lock"][key] = minutes

config.write(sys.stdout, space_around_delimiters=False)
PY

chmod --reference="$config_file" "$updated"
mv -- "$updated" "$config_file"
systemctl --user try-restart pomodoro-lock.service
notify-send -a "Pomodoro Lock" "Preset Updated" "Set to ${WORK_MIN}m work / ${BREAK_MIN}m break."

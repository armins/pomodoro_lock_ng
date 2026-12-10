#!/bin/sh
set -eu

dir=$(dirname -- "$0")
exec curl --disable --silent --show-error --fail --max-time 10 \
    --config "$dir/pushover.conf" --data-urlencode "message=$1" \
    https://api.pushover.net/1/messages.json

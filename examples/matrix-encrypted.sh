#!/bin/sh
set -eu

dir=$(dirname -- "$0")
export PATH="$PATH:$HOME/.local/bin"
exec matrix-commander --credentials "$dir/matrix-credentials.json" \
    --store "$dir/matrix-store" --message "$1"

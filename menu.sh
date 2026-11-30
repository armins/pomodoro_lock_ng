#!/usr/bin/env bash

DIR=$(dirname -- "$(realpath -- "$0")")
STATUS=$(cat /tmp/pom_status 2>/dev/null || echo "⏸ Paused")

CHOICE=$(zenity --list \
  --title="Pomodoro Lock ($STATUS)" \
  --text="Select an action or duration preset:" \
  --column="Action" --column="Details" \
  --width=560 --height=400 \
  "Pause / Resume" "Toggle automatic screen locks ($STATUS)" \
  "Classic (25m / 3m)" "Standard 25 min work, 3 min lock" \
  "Deep Work (50m / 10m)" "Extended 50 min work, 10 min lock" \
  "Ultradian (90m / 15m)" "Long 90 min focus, 15 min lock" \
  "Custom..." "Enter custom work and break minutes")

case "$CHOICE" in
  "Pause / Resume")
    "$DIR/toggle_service.sh"
    ;;
  "Classic (25m / 3m)")
    "$DIR/set_preset.sh" 25 3
    ;;
  "Deep Work (50m / 10m)")
    "$DIR/set_preset.sh" 50 10
    ;;
  "Ultradian (90m / 15m)")
    "$DIR/set_preset.sh" 90 15
    ;;
  "Custom...")
    CUSTOM=$(zenity --forms --title="Custom Pomodoro" \
      --width=400 --height=220 \
      --text="Enter durations in minutes:" \
      --add-entry="Work minutes (e.g. 40)" \
      --add-entry="Break minutes (e.g. 5)")
    if [ -n "$CUSTOM" ]; then
      IFS='|' read -r WORK BREAK <<< "$CUSTOM"
      [ -n "$WORK" ] && [ -n "$BREAK" ] && "$DIR/set_preset.sh" "$WORK" "$BREAK"
    fi
    ;;
esac

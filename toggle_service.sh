#!/usr/bin/env bash
set -e

state_dir="${XDG_STATE_HOME:-$HOME/.local/state}/pomodoro-lock"
mkdir -p -- "$state_dir"
exec 9>"$state_dir/control.lock"
flock 9

action=${1:-toggle}
if [[ $action == toggle ]]; then
    if [[ -e "$state_dir/paused" ]] || ! systemctl --user is-active --quiet pomodoro-lock.service; then
        action=resume
    else
        action=pause
    fi
fi

case "$action" in
    pause) touch -- "$state_dir/paused" ;;
    resume) rm -f -- "$state_dir/paused" ;;
    *) echo "Usage: $0 [pause|resume]" >&2; exit 2 ;;
esac

systemctl --user restart pomodoro-lock.service
if [[ $action == pause ]]; then
    notify-send -a "Pomodoro Lock" "Pomodoro Paused" "Automatic screen locks are now disabled."
else
    notify-send -a "Pomodoro Lock" "Pomodoro Resumed" "Work timer restarted."
fi

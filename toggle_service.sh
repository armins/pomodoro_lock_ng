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
    break-now)
        touch -- "$state_dir/break-now"
        # A service or standalone worker holds timer.lock for its entire lifetime.
        if flock -n "$state_dir/timer.lock" true && ! systemctl --user start pomodoro-lock.service; then
            rm -f -- "$state_dir/break-now"
            exit 1
        fi
        exit 0
        ;;
    pause) touch -- "$state_dir/paused" ;;
    resume) rm -f -- "$state_dir/paused" ;;
    *) echo "Usage: $0 [pause|resume|break-now]" >&2; exit 2 ;;
esac

rm -f -- "$state_dir/break-now"
systemctl --user restart pomodoro-lock.service
if [[ $action == pause ]]; then
    notify-send -a "Pomodoro Lock" "Pomodoro Paused" "Automatic screen locks are now disabled."
else
    notify-send -a "Pomodoro Lock" "Pomodoro Resumed" "Work timer restarted."
fi

#!/usr/bin/env python3
"""Start, stop, or temporarily suspend a standalone Pomodoro timer."""

import argparse
import subprocess
import sys
import time

from pomodoro_lock import (
    BASE_DIR,
    BREAK_REQUEST,
    PAUSED_FILE,
    set_status,
    take_timer_lock,
)


def toggle_on() -> None:
    BREAK_REQUEST.unlink(missing_ok=True)
    PAUSED_FILE.unlink(missing_ok=True)
    subprocess.Popen([sys.executable, BASE_DIR / "pomodoro_lock.py"])


def toggle_off() -> None:
    PAUSED_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    PAUSED_FILE.touch()
    with take_timer_lock():
        BREAK_REQUEST.unlink(missing_ok=True)
        set_status("⏸ Paused")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("on", help="start a fresh work interval")
    commands.add_parser("off", help="pause the timer")
    sleep = commands.add_parser("sleep", help="pause and then restart the timer")
    sleep.add_argument("minutes", type=int)
    args = parser.parse_args([arg.lower() for arg in sys.argv[1:]])

    if args.action == "off":
        toggle_off()
        return
    if args.action == "sleep":
        if args.minutes < 0:
            parser.error("minutes must be nonnegative")
        toggle_off()
        time.sleep(args.minutes * 60)
    toggle_on()


if __name__ == "__main__":
    main()

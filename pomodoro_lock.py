#!/usr/bin/env python3
import configparser
import fcntl
import math
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from getpass import getuser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.ini"
STATE_DIR = (
    Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "pomodoro-lock"
)
PAUSED_FILE = STATE_DIR / "paused"
STOP_REQUEST = STATE_DIR / "stop-request"
COUNTER_FILE = Path("/tmp/pom_counter")
STATUS_FILE = Path("/tmp/pom_status")
LOG_FILE = Path("/tmp/lastauth.log")


def log(msg: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"{timestamp} -- {getuser()} -- {Path(__file__).name} -- {msg}\n"
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line)


def set_status(text: str) -> None:
    STATUS_FILE.write_text(text, encoding="utf-8")


def notify(title: str, body: str) -> None:
    if shutil.which("notify-send"):
        subprocess.run(
            ["notify-send", "-u", "critical", "-a", "Pomodoro Lock", title, body],
            check=False,
        )


def get_counter() -> int:
    if not COUNTER_FILE.exists():
        return 0
    try:
        return int(COUNTER_FILE.read_text(encoding="utf-8").strip())
    except ValueError:
        return 0


def set_counter(value: int) -> None:
    COUNTER_FILE.write_text(str(value), encoding="utf-8")


@contextmanager
def take_timer_lock():
    """Let the previous timer finish its cleanup before taking over its status."""
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE_DIR / "timer.lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                STOP_REQUEST.touch()
                time.sleep(0.1)
        STOP_REQUEST.unlink(missing_ok=True)
        yield


def sleep_or_stop(seconds: float) -> None:
    time.sleep(seconds)
    if STOP_REQUEST.exists():
        raise SystemExit(0)


def session_lock_hint() -> str:
    state = subprocess.run(
        ["loginctl", "show-session", "auto", "--property=LockedHint", "--value"],
        capture_output=True,
        text=True,
        check=False,
    )
    return state.stdout.strip() if state.returncode == 0 else ""


def wait_for_unlock(hint: str) -> float:
    """Return the seconds from the first confirmed lock until unlock."""
    locked_since = None
    set_status("⏸ Waiting for unlock")
    while hint != "no":
        if hint == "yes" and locked_since is None:
            # Time spent suspended with the screen locked also counts as a break.
            locked_since = time.clock_gettime(time.CLOCK_BOOTTIME)
        sleep_or_stop(1)
        hint = session_lock_hint()
    if locked_since is None:
        return 0
    return time.clock_gettime(time.CLOCK_BOOTTIME) - locked_since


def work_interval(work_seconds: int, restart_after_seconds: float) -> None:
    hint = session_lock_hint()
    if hint != "no":
        wait_for_unlock(hint)

    deadline = time.monotonic() + work_seconds
    warned = False
    while (remaining := deadline - time.monotonic()) > 0:
        mins, secs = divmod(math.ceil(remaining), 60)
        set_status(f"🍅 {mins:02d}:{secs:02d}")
        if not warned and remaining <= 30 < work_seconds:
            notify("Pomodoro Break Soon", "Screen will lock in 30 seconds.")
            warned = True

        sleep_or_stop(min(1, remaining))
        hint = session_lock_hint()
        if hint != "no":
            remaining = max(0, deadline - time.monotonic())
            if wait_for_unlock(hint) > restart_after_seconds:
                remaining = work_seconds
                warned = False
                notify(
                    "Pomodoro Restarted",
                    "Welcome back. A fresh work interval starts now.",
                )
            deadline = time.monotonic() + remaining


def enforce_lock(duration_seconds: int) -> None:
    end_time = time.monotonic() + duration_seconds
    while (remaining := end_time - time.monotonic()) > 0:
        mins, secs = divmod(math.ceil(remaining), 60)
        set_status(f"🔒 {mins:02d}:{secs:02d}")
        subprocess.run(["loginctl", "lock-session"], check=True)
        sleep_or_stop(min(2, remaining))


def run_cycle(
    work_seconds: int, short_break_seconds: int, restart_percent: float
) -> None:
    counter = get_counter()
    extended = counter >= 4
    break_seconds = short_break_seconds * 5 if extended else short_break_seconds
    log(f"pomodoro timer started ({work_seconds}s work / {break_seconds}s break)")
    work_interval(work_seconds, break_seconds * restart_percent / 100)
    log("extended break started" if extended else "break started")
    enforce_lock(break_seconds)
    set_counter(0 if extended else counter + 1)
    log("break ended")


def duration_seconds(key: str, minutes: str) -> int:
    try:
        seconds = int(float(minutes) * 60)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{key} must be a finite number of minutes.") from exc
    if seconds < 1:
        raise ValueError(f"{key} must be at least one second.")
    return seconds


def read_settings() -> tuple[int, int, float]:
    config = configparser.ConfigParser(interpolation=None)
    try:
        with CONFIG_FILE.open(encoding="utf-8") as source:
            config.read_file(source)
        work = duration_seconds("awaketime", config.get("pomodoro_lock", "awaketime"))
        rest = duration_seconds("sleeptime", config.get("pomodoro_lock", "sleeptime"))
        restart_percent = config.getfloat(
            "pomodoro_lock", "manual_lock_restart_percent", fallback=80
        )
        if not 0 <= restart_percent <= 100:
            raise ValueError("manual_lock_restart_percent must be between 0 and 100.")
    except (configparser.Error, OSError, ValueError) as exc:
        sys.exit(f"Could not load {CONFIG_FILE}: {exc}")
    return work, rest, restart_percent


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with take_timer_lock():
        try:
            if PAUSED_FILE.exists():
                set_status("⏸ Paused")
                while True:
                    sleep_or_stop(1)
            run_cycle(*read_settings())
        finally:
            set_status("⏸ Paused")


if __name__ == "__main__":
    main()

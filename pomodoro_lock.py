#!/usr/bin/env python3
import configparser
import fcntl
import math
import os
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from getpass import getuser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.ini"
BREAK_WARNING_SECONDS = 30
BREAK_FINISHED_HOOK = (
    Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "pomodoro-lock"
    / "break-finished"
)
BREAK_HOOK_TIMEOUT = 15
STATE_DIR = (
    Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "pomodoro-lock"
)
PAUSED_FILE = STATE_DIR / "paused"
BREAK_REQUEST = STATE_DIR / "break-now"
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
    try:
        subprocess.run(
            ["notify-send", "-u", "critical", "-a", "Pomodoro Lock", title, body],
            check=False,
            timeout=3,
        )
    except FileNotFoundError:
        pass
    except (OSError, subprocess.TimeoutExpired):
        log("Desktop notification could not be delivered")


def play_break_bell() -> None:
    try:
        subprocess.run(["canberra-gtk-play", "--id=bell"], check=True, timeout=3)
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"Could not play the break bell: {exc}")


def run_break_finished_hook() -> None:
    try:
        if not BREAK_FINISHED_HOOK.exists():
            return
        subprocess.run(
            [BREAK_FINISHED_HOOK, "Break finished."],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=BREAK_HOOK_TIMEOUT,
            check=True,
        )
    except subprocess.TimeoutExpired:
        log(f"Break-finished hook timed out after {BREAK_HOOK_TIMEOUT} seconds")
    except subprocess.CalledProcessError as exc:
        log(f"Break-finished hook exited with status {exc.returncode}")
    except OSError as exc:
        log(f"Could not run break-finished hook: {exc.strerror}")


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


class BreakRequested(Exception):
    """Leave the current countdown or dialog to start the requested break."""


def consume_break_request() -> bool:
    try:
        BREAK_REQUEST.unlink()
    except FileNotFoundError:
        return False
    return True


def sleep_or_stop(seconds: float) -> None:
    time.sleep(seconds)
    if STOP_REQUEST.exists():
        raise SystemExit(0)
    if BREAK_REQUEST.exists():
        raise BreakRequested


def session_lock_hint() -> str:
    state = subprocess.run(
        ["loginctl", "show-session", "auto", "--property=LockedHint", "--value"],
        capture_output=True,
        text=True,
        check=False,
    )
    return state.stdout.strip() if state.returncode == 0 else ""


def wait_for_unlock(hint: str) -> float:
    """Measure the time from the first confirmed manual lock until unlock."""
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


def flash_warning() -> None:
    try:
        subprocess.run(
            [
                "gdbus",
                "emit",
                "--session",
                "--object-path",
                "/org/pomodoro/Lock",
                "--signal",
                "org.pomodoro.Lock.BreakWarning",
            ],
            check=True,
            timeout=1,
        )
    except (OSError, subprocess.SubprocessError):
        log("Could not send break warning to the GNOME extension")


def work_interval(
    work_seconds: int,
    restart_after_seconds: float,
    break_description: str,
    flash_before_lock: bool = False,
) -> None:
    remaining = work_seconds
    hint = session_lock_hint()
    if hint != "no" and wait_for_unlock(hint) > 0:
        remaining = max(remaining, BREAK_WARNING_SECONDS)

    deadline = time.monotonic() + remaining
    warned = False
    while (remaining := deadline - time.monotonic()) > 0:
        mins, secs = divmod(math.ceil(remaining), 60)
        set_status(f"🍅 {mins:02d}:{secs:02d}")
        if not warned and remaining <= BREAK_WARNING_SECONDS < work_seconds:
            if flash_before_lock:
                flash_warning()
            notify(
                "Pomodoro Break Soon",
                f"Screen will lock in {BREAK_WARNING_SECONDS} seconds. {break_description}",
            )
            warned = True

        sleep_or_stop(min(1, remaining))
        hint = session_lock_hint()
        if hint != "no":
            remaining = max(0, deadline - time.monotonic())
            locked_for = wait_for_unlock(hint)
            if locked_for > restart_after_seconds:
                remaining = work_seconds
                warned = False
                notify(
                    "Pomodoro Restarted",
                    "Welcome back. A fresh work interval starts now.",
                )
            if locked_for > 0 and remaining < BREAK_WARNING_SECONDS:
                remaining = BREAK_WARNING_SECONDS
                warned = False
            deadline = time.monotonic() + remaining


def take_break(duration_seconds: int) -> bool:
    """Lock once and return whether the full break elapsed."""
    # A service restart during the break must also wait for an explicit resume.
    PAUSED_FILE.touch()
    subprocess.run(["loginctl", "lock-session"], check=True)
    end_time = time.clock_gettime(time.CLOCK_BOOTTIME) + duration_seconds
    saw_lock = False
    while True:
        hint = session_lock_hint()
        remaining = end_time - time.clock_gettime(time.CLOCK_BOOTTIME)
        if remaining <= 0:
            return True
        # GNOME can still report unlocked just after the lock request.
        if hint == "yes":
            saw_lock = True
        elif saw_lock and hint == "no":
            return False
        mins, secs = divmod(math.ceil(remaining), 60)
        set_status(f"🔒 {mins:02d}:{secs:02d}")
        sleep_or_stop(min(1, remaining))


def run_cycle(
    work_seconds: int,
    short_break_seconds: int,
    restart_percent: float,
    flash_before_lock: bool = False,
    *,
    start_with_break: bool = False,
) -> None:
    counter = get_counter()
    extended = counter >= 4
    break_seconds = short_break_seconds * 4 if extended else short_break_seconds
    if not start_with_break:
        minutes, seconds = divmod(break_seconds, 60)
        break_description = (
            f"{'Extended break' if extended else 'Break'}: {minutes}:{seconds:02d}."
        )
        log(f"pomodoro timer started ({work_seconds}s work / {break_seconds}s break)")
        work_interval(
            work_seconds,
            break_seconds * restart_percent / 100,
            break_description,
            flash_before_lock,
        )
    log("extended break started" if extended else "break started")
    if not take_break(break_seconds):
        log("break ended early on unlock; completion reminder skipped")
        return
    set_counter(0 if extended else counter + 1)
    log("break ended")
    set_status("🔔 Break finished")
    if session_lock_hint() == "yes":
        play_break_bell()
    run_break_finished_hook()


def duration_seconds(key: str, minutes: str) -> int:
    try:
        seconds = int(float(minutes) * 60)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{key} must be a finite number of minutes.") from exc
    if seconds < 1:
        raise ValueError(f"{key} must be at least one second.")
    return seconds


def ensure_config() -> None:
    if CONFIG_FILE.exists():
        return
    defaults = CONFIG_FILE.with_suffix(".ini.example").read_bytes()
    with tempfile.NamedTemporaryFile(dir=CONFIG_FILE.parent) as copy:
        copy.write(defaults)
        copy.flush()
        # Publish only the complete file, even if a preset is selected during startup.
        try:
            os.link(copy.name, CONFIG_FILE)
        except FileExistsError:
            pass


def read_config() -> configparser.ConfigParser:
    config = configparser.ConfigParser(interpolation=None)
    try:
        ensure_config()
        with CONFIG_FILE.open(encoding="utf-8") as source:
            config.read_file(source)
    except (configparser.Error, OSError) as exc:
        sys.exit(f"Could not load {CONFIG_FILE}: {exc}")
    return config


def read_settings() -> tuple[int, int, float, bool]:
    config = read_config()
    try:
        work = duration_seconds("awaketime", config.get("pomodoro_lock", "awaketime"))
        rest = duration_seconds("sleeptime", config.get("pomodoro_lock", "sleeptime"))
        flash_before_lock = config.getboolean(
            "pomodoro_lock", "flash_before_lock", fallback=False
        )
        restart_percent = config.getfloat(
            "pomodoro_lock", "manual_lock_restart_percent", fallback=80
        )
        if not 0 <= restart_percent <= 100:
            raise ValueError("manual_lock_restart_percent must be between 0 and 100.")
    except (configparser.Error, OSError, ValueError) as exc:
        sys.exit(f"Could not load {CONFIG_FILE}: {exc}")
    return work, rest, restart_percent, flash_before_lock


def confirm_next_interval() -> bool:
    set_status("⏸ Paused")
    while session_lock_hint() != "no":
        sleep_or_stop(1)
    config = read_config()
    try:
        work_seconds = duration_seconds(
            "awaketime", config.get("pomodoro_lock", "awaketime")
        )
        all_workspaces = config.getboolean(
            "pomodoro_lock", "prompt_on_all_workspaces", fallback=False
        )
    except (configparser.Error, ValueError) as exc:
        sys.exit(f"Could not load {CONFIG_FILE}: {exc}")

    minutes, seconds = divmod(work_seconds, 60)
    question = f"Start a {minutes}-minute work interval?"
    if seconds:
        duration = f"{minutes} min {seconds} sec" if minutes else f"{seconds} sec"
        question = f"Start a work interval of {duration}?"
    # Break Display recognizes this window title when the prompt should follow you.
    title = "Pomodoro Lock — Start timer" if all_workspaces else "Pomodoro Lock"
    try:
        with subprocess.Popen(
            [
                "zenity",
                "--question",
                f"--title={title}",
                f"--text={question}",
                "--ok-label=Start timer",
                "--cancel-label=Stay paused",
                "--default-cancel",
            ]
        ) as dialog:
            try:
                while dialog.poll() is None:
                    sleep_or_stop(0.25)
                return dialog.returncode == 0 and not STOP_REQUEST.exists()
            finally:
                if dialog.poll() is None:
                    dialog.kill()
    except OSError:
        log("Next-interval prompt unavailable; timer stays paused")
        return False


def wait_while_paused(*, after_break: bool = False) -> bool:
    set_status("⏸ Paused")
    try:
        prompt = read_config().getboolean(
            "pomodoro_lock", "prompt_on_unlock", fallback=False
        )
    except ValueError as exc:
        sys.exit(f"Invalid prompt_on_unlock in {CONFIG_FILE}: {exc}")
    if after_break and not prompt:
        return False
    saw_lock = False
    while True:
        if prompt:
            hint = session_lock_hint()
            if hint == "yes":
                saw_lock = True
            elif hint == "no" and saw_lock:
                saw_lock = False
                if confirm_next_interval():
                    return True
        sleep_or_stop(1)


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with take_timer_lock():
        try:
            while True:
                try:
                    start_with_break = consume_break_request()
                    if not start_with_break and PAUSED_FILE.exists():
                        wait_while_paused()
                        PAUSED_FILE.unlink(missing_ok=True)
                    run_cycle(*read_settings(), start_with_break=start_with_break)
                    if not confirm_next_interval() and not wait_while_paused(
                        after_break=True
                    ):
                        break
                    PAUSED_FILE.unlink(missing_ok=True)
                except BreakRequested:
                    continue
        finally:
            set_status("⏸ Paused")


if __name__ == "__main__":
    main()

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pomodoro_lock as timer


class TimerModeTests(unittest.TestCase):
    def test_standalone_takeover_waits_for_previous_worker_to_clean_up(self):
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, XDG_STATE_HOME=directory)
            worker = """
from pomodoro_lock import take_timer_lock, sleep_or_stop
with take_timer_lock():
    print("running", flush=True)
    try:
        while True:
            sleep_or_stop(0.02)
    finally:
        print("stopped", flush=True)
"""
            with subprocess.Popen(
                [sys.executable, "-B", "-c", worker],
                cwd=timer.BASE_DIR,
                env=env,
                stdout=subprocess.PIPE,
                text=True,
            ) as old:
                try:
                    assert old.stdout is not None
                    self.assertEqual(old.stdout.readline().strip(), "running")
                    subprocess.run(
                        [
                            sys.executable,
                            "-B",
                            "-c",
                            "from pomodoro_lock import take_timer_lock\nwith take_timer_lock(): pass",
                        ],
                        cwd=timer.BASE_DIR,
                        env=env,
                        check=True,
                        timeout=3,
                    )
                    output, _ = old.communicate(timeout=3)
                    self.assertEqual(old.returncode, 0)
                    self.assertEqual(output.strip(), "stopped")
                finally:
                    if old.poll() is None:
                        old.terminate()

    def test_service_restarts_preserve_the_menu_pause_until_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = dict(
                os.environ,
                XDG_STATE_HOME=directory,
                PATH=f"{root}:{os.environ['PATH']}",
            )
            systemctl = root / "systemctl"
            systemctl.write_text("""#!/bin/sh
case "$2" in
    is-active) test -f "$XDG_STATE_HOME/active" ;;
    restart) touch "$XDG_STATE_HOME/active" ;;
    *) exit 1 ;;
esac
""")
            systemctl.chmod(0o755)
            (root / "notify-send").symlink_to("/bin/true")

            toggle = timer.BASE_DIR / "toggle_service.sh"
            pause_marker = root / "pomodoro-lock/paused"
            subprocess.run([toggle], env=env, check=True)
            self.assertTrue((root / "active").exists())
            self.assertFalse(pause_marker.exists())
            subprocess.run([toggle], env=env, check=True)
            self.assertTrue(pause_marker.exists())
            status = root / "status"
            worker = """
import sys
from pathlib import Path
import pomodoro_lock as timer
root = Path(sys.argv[1])
timer.STATUS_FILE = root / "status"
timer.COUNTER_FILE = root / "counter"
timer.LOG_FILE = root / "log"
timer.CONFIG_FILE = root / "config.ini"
timer.session_lock_hint = lambda: "no"
timer.main()
"""
            (root / "config.ini").write_text(
                "[pomodoro_lock]\nawaketime=25\nsleeptime=3\n"
            )
            for expected in ("⏸ Paused", "⏸ Paused", "🍅"):
                if expected == "🍅":
                    subprocess.run([toggle], env=env, check=True)
                status.write_text("previous process")
                with subprocess.Popen(
                    [sys.executable, "-B", "-c", worker, directory],
                    cwd=timer.BASE_DIR,
                    env=env,
                ) as process:
                    try:
                        deadline = time.monotonic() + 3
                        while not status.read_text().startswith(expected):
                            self.assertIsNone(process.poll())
                            self.assertLess(
                                time.monotonic(), deadline, status.read_text()
                            )
                            time.sleep(0.02)
                        self.assertEqual((root / "log").exists(), expected == "🍅")
                    finally:
                        process.terminate()
                        process.wait(timeout=3)
                self.assertEqual(status.read_text(), "⏸ Paused")


class ManualLockTests(unittest.TestCase):
    def simulate_cycle(self, changes, *, completed=0, percent=80, suspend_at=None):
        """Run a 60-second work interval against a timeline of loginctl lock hints."""
        now = 0
        notifications = []
        breaks = []

        def hint():
            return next((value for at, value in reversed(changes) if at <= now), "no")

        def sleep(seconds):
            nonlocal now
            now += seconds
            self.assertLess(now, 500, "work interval never finished")

        def boottime(clock_id):
            self.assertEqual(clock_id, timer.time.CLOCK_BOOTTIME)
            return now + (3600 if suspend_at is not None and now >= suspend_at else 0)

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(timer, "COUNTER_FILE", Path(directory) / "counter"),
            patch.object(timer, "STATUS_FILE", Path(directory) / "status"),
            patch.object(timer, "LOG_FILE", Path(directory) / "log"),
            patch.object(timer, "STOP_REQUEST", Path(directory) / "stop-request"),
            patch.object(timer, "session_lock_hint", hint),
            patch.object(timer.time, "monotonic", lambda: now),
            patch.object(timer.time, "clock_gettime", boottime),
            patch.object(timer.time, "sleep", sleep),
            patch.object(
                timer, "notify", lambda title, body: notifications.append((now, title))
            ),
            patch.object(
                timer, "enforce_lock", lambda duration: breaks.append((now, duration))
            ),
        ):
            timer.set_counter(completed)
            timer.run_cycle(60, 10, percent)
            self.assertEqual(
                timer.get_counter(), 0 if completed >= 4 else completed + 1
            )
        return notifications, breaks

    def test_separate_short_locks_resume_even_at_the_cutoff(self):
        notices, breaks = self.simulate_cycle(
            [(5, "yes"), (11, "no"), (40, "yes"), (48, "no")]
        )
        self.assertEqual(notices, [(36, "Pomodoro Break Soon")])
        self.assertEqual(breaks, [(74, 10)])

    def test_long_lock_restarts_on_unlock_and_rearms_the_warning(self):
        notices, breaks = self.simulate_cycle([(35, "yes"), (44, "no")])
        self.assertEqual(
            notices,
            [
                (30, "Pomodoro Break Soon"),
                (44, "Pomodoro Restarted"),
                (74, "Pomodoro Break Soon"),
            ],
        )
        self.assertEqual(breaks, [(104, 10)])

    def test_threshold_uses_configured_percent_of_the_upcoming_extended_break(self):
        notices, breaks = self.simulate_cycle(
            [(10, "yes"), (35, "no"), (55, "yes"), (81, "no")], completed=4, percent=50
        )
        self.assertIn((81, "Pomodoro Restarted"), notices)
        self.assertNotIn((35, "Pomodoro Restarted"), notices)
        self.assertEqual(breaks, [(141, 50)])

    def test_starting_locked_and_losing_the_session_hint_do_not_trigger_restarts(self):
        notices, breaks = self.simulate_cycle(
            [(0, "yes"), (100, "no"), (115, ""), (135, "no")]
        )
        self.assertEqual(notices, [(150, "Pomodoro Break Soon")])
        self.assertEqual(breaks, [(180, 10)])

    def test_time_suspended_during_a_manual_lock_counts_toward_the_threshold(self):
        notices, breaks = self.simulate_cycle([(10, "yes"), (12, "no")], suspend_at=11)
        self.assertIn((12, "Pomodoro Restarted"), notices)
        self.assertEqual(breaks, [(72, 10)])

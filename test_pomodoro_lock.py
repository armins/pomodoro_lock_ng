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


class CycleTests(unittest.TestCase):
    def simulate_cycle(
        self,
        changes,
        *,
        completed=0,
        percent=80,
        suspend_at=None,
        early_unlock=False,
        flash=False,
    ):
        """Run a full cycle against a timeline of loginctl lock hints."""
        now = 0
        notifications = []
        lock_requests = []

        def lock(command, *, check):
            self.assertEqual(command, ["loginctl", "lock-session"])
            self.assertTrue(check)
            self.assertTrue(timer.PAUSED_FILE.is_file(), "persist pause before locking")
            lock_requests.append(now)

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
            patch.object(timer, "PAUSED_FILE", Path(directory) / "paused"),
            patch.object(timer, "BREAK_FINISHED_HOOK", Path(directory) / "no-hook"),
            patch.object(timer, "STOP_REQUEST", Path(directory) / "stop-request"),
            patch.object(timer, "session_lock_hint", hint),
            patch.object(timer.time, "monotonic", lambda: now),
            patch.object(timer.time, "clock_gettime", boottime),
            patch.object(timer.time, "sleep", sleep),
            patch.object(
                timer, "notify", lambda title, body: notifications.append((now, title))
            ),
            patch.object(timer.subprocess, "run", lock),
        ):
            timer.set_counter(completed)
            timer.run_cycle(60, 10, percent, flash)
            self.assertTrue(timer.PAUSED_FILE.is_file())
            expected = 0 if completed >= 4 else completed + 1
            self.assertEqual(
                timer.get_counter(), completed if early_unlock else expected
            )
        self.assertEqual(len(lock_requests), 1)
        return notifications, (lock_requests[0], now)

    def test_flash_follows_the_pre_lock_warning_only_when_enabled(self):
        for enabled in (False, True):
            with (
                self.subTest(enabled=enabled),
                patch.object(timer, "flash_warning") as pulse,
            ):
                self.simulate_cycle([], flash=enabled)
                self.assertEqual(pulse.call_count, int(enabled))

    def test_separate_short_locks_resume_even_at_the_cutoff(self):
        notices, breaks = self.simulate_cycle(
            [(5, "yes"), (11, "no"), (35, "yes"), (43, "no")]
        )
        self.assertEqual(
            notices, [(44, "Pomodoro Break Soon"), (84, "Pomodoro Break Finished")]
        )
        self.assertEqual(breaks, (74, 84))

    def test_manual_unlock_at_work_deadline_gives_a_full_warning_before_locking(self):
        for lock_at in (59, 60):
            with self.subTest(lock_at=lock_at):
                notices, interval = self.simulate_cycle([(lock_at, "yes"), (62, "no")])
                self.assertIn((62, "Pomodoro Break Soon"), notices)
                self.assertEqual(interval, (92, 102))

    def test_long_lock_restarts_on_unlock_and_rearms_the_warning(self):
        notices, breaks = self.simulate_cycle([(35, "yes"), (44, "no")])
        self.assertEqual(
            notices,
            [
                (30, "Pomodoro Break Soon"),
                (44, "Pomodoro Restarted"),
                (74, "Pomodoro Break Soon"),
                (114, "Pomodoro Break Finished"),
            ],
        )
        self.assertEqual(breaks, (104, 114))

    def test_threshold_uses_configured_percent_of_the_upcoming_extended_break(self):
        notices, breaks = self.simulate_cycle(
            [(10, "yes"), (35, "no"), (55, "yes"), (81, "no")], completed=4, percent=50
        )
        self.assertIn((81, "Pomodoro Restarted"), notices)
        self.assertNotIn((35, "Pomodoro Restarted"), notices)
        self.assertEqual(breaks, (141, 191))

    def test_starting_locked_and_losing_the_session_hint_do_not_trigger_restarts(self):
        notices, breaks = self.simulate_cycle(
            [(0, "yes"), (100, "no"), (115, ""), (135, "no")]
        )
        self.assertEqual(
            notices, [(150, "Pomodoro Break Soon"), (190, "Pomodoro Break Finished")]
        )
        self.assertEqual(breaks, (180, 190))

    def test_time_suspended_during_a_manual_lock_counts_toward_the_threshold(self):
        notices, breaks = self.simulate_cycle([(10, "yes"), (12, "no")], suspend_at=11)
        self.assertIn((12, "Pomodoro Restarted"), notices)
        self.assertEqual(breaks, (72, 82))

    def test_early_unlock_ends_a_short_or_extended_break(self):
        for completed in (3, 4):
            with self.subTest(completed=completed):
                notices, interval = self.simulate_cycle(
                    [(62, "yes"), (63, ""), (65, "no")],
                    completed=completed,
                    early_unlock=True,
                )
                self.assertEqual(interval, (60, 65))
                self.assertEqual(notices, [(30, "Pomodoro Break Soon")])

    def test_break_that_elapsed_during_suspend_sends_its_reminder_on_wake(self):
        notices, interval = self.simulate_cycle([(61, "yes")], suspend_at=65)
        self.assertEqual(interval, (60, 65))
        self.assertEqual(notices[-1], (65, "Pomodoro Break Finished"))

    def test_full_break_sends_one_reminder_at_its_deadline(self):
        for completed, deadline in ((3, 70), (4, 110)):
            with self.subTest(completed=completed):
                changes = [(61, "yes"), (63, ""), (65, "yes")]
                if completed == 4:
                    changes.append((deadline, "no"))
                notices, interval = self.simulate_cycle(changes, completed=completed)
                self.assertEqual(interval, (60, deadline))
                self.assertEqual(
                    notices,
                    [
                        (30, "Pomodoro Break Soon"),
                        (deadline, "Pomodoro Break Finished"),
                    ],
                )


class BreakReminderTests(unittest.TestCase):
    def test_hook_receives_the_desktop_message_and_failures_do_not_abort(self):
        with tempfile.TemporaryDirectory(prefix="pomodoro hooks ") as directory:
            hook = Path(directory) / "break-finished"
            log = Path(directory) / "log"
            with (
                patch.object(timer, "BREAK_FINISHED_HOOK", hook),
                patch.object(timer, "LOG_FILE", log),
                patch.object(timer, "notify") as desktop,
            ):
                for status in (0, 7):
                    hook.write_text(
                        '#!/bin/sh\nprintf "%s\\n" "$#" "$1" >> "$0.out"\n'
                        f"exit {status}\n"
                    )
                    hook.chmod(0o700)
                    timer.notify_break_finished()
                message = "Break finished."
                self.assertEqual(
                    Path(f"{hook}.out").read_text().splitlines(),
                    ["1", message, "1", message],
                )
                desktop.assert_called_with("Pomodoro Break Finished", message)
                self.assertIn("exited with status 7", log.read_text())

    def test_slow_hook_times_out(self):
        with tempfile.TemporaryDirectory() as directory:
            hook = Path(directory) / "break-finished"
            hook.write_text("#!/bin/sh\nexec sleep 30\n")
            hook.chmod(0o700)
            log = Path(directory) / "log"
            with (
                patch.object(timer, "BREAK_FINISHED_HOOK", hook),
                patch.object(timer, "BREAK_HOOK_TIMEOUT", 0.1),
                patch.object(timer, "LOG_FILE", log),
                patch.object(timer, "notify"),
            ):
                timer.notify_break_finished()
            self.assertIn("timed out", log.read_text())

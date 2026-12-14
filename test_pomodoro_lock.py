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
    def test_idle_prompt_rearms_only_after_another_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.ini"
            config.write_text("[pomodoro_lock]\nprompt_on_unlock=true\n")
            hints = iter(["no", "", "yes", "", "no", "no", "yes", "no"])
            seen = []

            def hint():
                seen.append(next(hints))
                return seen[-1]

            prompts = []

            def answer():
                prompts.append(len(seen))
                return len(prompts) == 2

            with (
                patch.object(timer, "CONFIG_FILE", config),
                patch.object(timer, "STATUS_FILE", Path(directory) / "status"),
                patch.object(timer, "session_lock_hint", hint),
                patch.object(timer, "sleep_or_stop", lambda _: None),
                patch.object(timer, "confirm_next_interval", answer),
            ):
                self.assertTrue(timer.wait_while_paused())
                self.assertEqual(prompts, [5, 8])
                config.write_text("[pomodoro_lock]\n")
                self.assertFalse(timer.wait_while_paused(after_prompt=True))

    def test_post_break_prompt_waits_for_unlock_and_requires_acceptance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dialog = root / "zenity"
            dialog.write_text(
                '#!/bin/sh\ntest -f "$UNLOCKED" || exit 99\n'
                'printf "%s\\n" "$@" > "$0.args"\nexit "$ANSWER"\n'
            )
            dialog.chmod(0o700)
            unlocked = root / "unlocked"
            config = root / "config.ini"
            for answer, work, placement, title, question in (
                (
                    "0",
                    "25",
                    "prompt_on_all_workspaces=true",
                    "Pomodoro Lock — Start timer",
                    "Start a 25-minute work interval?",
                ),
                (
                    "1",
                    "1.5",
                    "prompt_on_all_workspaces=false",
                    "Pomodoro Lock",
                    "Start a work interval of 1 min 30 sec?",
                ),
                ("5", "0.5", "", "Pomodoro Lock", "Start a work interval of 30 sec?"),
            ):
                with self.subTest(answer=answer):
                    config.write_text(
                        f"[pomodoro_lock]\nawaketime={work}\n{placement}\n"
                    )
                    hints = iter(["yes", "", "no"])

                    def session_hint():
                        hint = next(hints)
                        if hint == "no":
                            unlocked.touch()
                        return hint

                    with (
                        patch.dict(
                            os.environ,
                            PATH=directory,
                            ANSWER=answer,
                            UNLOCKED=str(unlocked),
                        ),
                        patch.object(timer, "STATUS_FILE", root / "status"),
                        patch.object(timer, "CONFIG_FILE", config),
                        patch.object(timer, "STOP_REQUEST", root / "stop"),
                        patch.object(timer, "session_lock_hint", session_hint),
                        patch.object(
                            timer, "sleep_or_stop", lambda _: time.sleep(0.001)
                        ),
                    ):
                        self.assertEqual(timer.confirm_next_interval(), answer == "0")
                        self.assertEqual(timer.STATUS_FILE.read_text(), "⏸ Paused")
                        args = (root / "zenity.args").read_text().splitlines()
                        self.assertIn(f"--text={question}", args)
                        self.assertIn(f"--title={title}", args)
                        self.assertIn("--default-cancel", args)
                    unlocked.unlink()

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
        bell_at=None,
        break_now_at=(),
        paused=False,
        expected_locks=1,
        accept_at=None,
    ):
        """Run a full cycle against a timeline of loginctl lock hints."""
        now = 0
        notifications = []
        bells = []
        break_reminders = []
        lock_requests = []

        def answer():
            self.assertTrue(timer.PAUSED_FILE.is_file())
            return now == accept_at

        def lock(command, *, check):
            self.assertEqual(command, ["loginctl", "lock-session"])
            self.assertTrue(check)
            self.assertTrue(timer.PAUSED_FILE.is_file(), "persist pause before locking")
            lock_requests.append(now)

        def hint():
            return next((value for at, value in reversed(changes) if at <= now), "no")

        def press_break_shortcut():
            subprocess.check_call(
                [timer.BASE_DIR / "toggle_service.sh", "break-now"],
                env=dict(
                    os.environ,
                    XDG_STATE_HOME=directory,
                    XDG_RUNTIME_DIR=directory,
                    DBUS_SESSION_BUS_ADDRESS=f"unix:path={directory}/bus",
                    PATH=f"{directory}:{os.environ['PATH']}",
                ),
            )

        def sleep(seconds):
            nonlocal now
            now += seconds
            if now in break_now_at:
                press_break_shortcut()
            self.assertLess(now, 500, "work interval never finished")

        def boottime(clock_id):
            self.assertEqual(clock_id, timer.time.CLOCK_BOOTTIME)
            return now + (3600 if suspend_at is not None and now >= suspend_at else 0)

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(timer, "COUNTER_FILE", Path(directory) / "counter"),
            patch.object(timer, "STATUS_FILE", Path(directory) / "status"),
            patch.object(timer, "LOG_FILE", Path(directory) / "log"),
            patch.object(timer, "STATE_DIR", Path(directory) / "pomodoro-lock"),
            patch.object(
                timer, "PAUSED_FILE", Path(directory) / "pomodoro-lock/paused"
            ),
            patch.object(
                timer, "BREAK_REQUEST", Path(directory) / "pomodoro-lock/break-now"
            ),
            patch.object(timer, "CONFIG_FILE", Path(directory) / "config.ini"),
            patch.object(timer, "read_settings", return_value=(60, 10, percent, flash)),
            patch.object(timer, "confirm_next_interval", side_effect=answer),
            patch.object(timer.signal, "signal"),
            patch.object(timer, "play_break_bell", lambda: bells.append(now)),
            patch.object(
                timer, "run_break_finished_hook", lambda: break_reminders.append(now)
            ),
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
            timer.CONFIG_FILE.write_text("[pomodoro_lock]\nprompt_on_unlock=false\n")
            timer.STATE_DIR.mkdir()
            if paused:
                timer.PAUSED_FILE.touch()
            if 0 in break_now_at:
                systemctl = Path(directory) / "systemctl"
                systemctl.write_text('#!/bin/sh\necho "$@" > "$0.args"\n')
                systemctl.chmod(0o700)
                press_break_shortcut()
                self.assertEqual(
                    Path(f"{systemctl}.args").read_text().strip(),
                    "--user start pomodoro-lock.service",
                )
            timer.set_counter(completed)
            timer.main()
            self.assertFalse(timer.BREAK_REQUEST.exists())
            self.assertTrue(timer.PAUSED_FILE.is_file())
            expected = 0 if completed >= 4 else completed + 1
            if not expected_locks:
                self.assertEqual(timer.get_counter(), completed)
                self.assertEqual(lock_requests, [])
                self.assertEqual(break_reminders, [])
                return notifications, (None, now)
            self.assertEqual(
                timer.get_counter(), completed if early_unlock else expected
            )
        self.assertEqual(len(lock_requests), expected_locks)
        self.assertEqual(bells, [] if bell_at is None else [bell_at])
        self.assertEqual(break_reminders, [] if early_unlock else [now])
        return notifications, (lock_requests[-1], now)

    def test_shortcut_restarts_the_due_break_at_full_length(self):
        for completed, end in ((0, 17), (4, 47)):
            with self.subTest(completed=completed):
                notices, interval = self.simulate_cycle(
                    [(6, "yes")],
                    completed=completed,
                    break_now_at=(5, 7),
                    bell_at=end,
                    expected_locks=2,
                )
                self.assertEqual(interval, (7, end))
                self.assertEqual(notices, [])

    def test_shortcut_starts_a_break_from_stopped_or_paused(self):
        for press_at in (0, 5):
            with self.subTest(press_at=press_at):
                notices, interval = self.simulate_cycle(
                    [], paused=True, break_now_at=(press_at,)
                )
                self.assertEqual(interval, (press_at, press_at + 10))
                self.assertEqual(notices, [])

    def test_explicit_break_during_a_manual_lock_starts_counting_immediately(self):
        _, interval = self.simulate_cycle([(2, "yes")], break_now_at=(5,), bell_at=15)
        self.assertEqual(interval, (5, 15))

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
        self.assertEqual(notices, [(44, "Pomodoro Break Soon")])
        self.assertEqual(breaks, (74, 84))

    def test_manual_unlock_at_work_deadline_gives_a_full_warning_before_locking(self):
        for lock_at in (59, 60):
            with self.subTest(lock_at=lock_at):
                notices, interval = self.simulate_cycle([(lock_at, "yes"), (62, "no")])
                self.assertIn((62, "Pomodoro Break Soon"), notices)
                self.assertEqual(interval, (92, 102))

    def test_declining_after_a_long_lock_preserves_the_break_cycle(self):
        notices, interval = self.simulate_cycle(
            [(5, "yes"), (14, "no")], completed=3, expected_locks=0
        )
        self.assertEqual(notices, [])
        self.assertEqual(interval, (None, 14))

    def test_accepting_after_a_long_lock_starts_fresh_and_rearms_the_warning(self):
        notices, breaks = self.simulate_cycle([(35, "yes"), (44, "no")], accept_at=44)
        self.assertEqual(
            notices,
            [
                (30, "Pomodoro Break Soon"),
                (74, "Pomodoro Break Soon"),
            ],
        )
        self.assertEqual(breaks, (104, 114))

    def test_threshold_uses_configured_percent_of_the_upcoming_extended_break(self):
        notices, breaks = self.simulate_cycle(
            [(10, "yes"), (30, "no"), (55, "yes"), (76, "no")],
            completed=4,
            percent=50,
            accept_at=76,
        )
        self.assertEqual(
            notices, [(50, "Pomodoro Break Soon"), (106, "Pomodoro Break Soon")]
        )
        self.assertEqual(breaks, (136, 176))

    def test_starting_locked_and_losing_the_session_hint_do_not_trigger_restarts(self):
        notices, breaks = self.simulate_cycle(
            [(0, "yes"), (100, "no"), (115, ""), (135, "no")]
        )
        self.assertEqual(notices, [(150, "Pomodoro Break Soon")])
        self.assertEqual(breaks, (180, 190))

    def test_time_suspended_during_a_manual_lock_counts_toward_the_threshold(self):
        notices, breaks = self.simulate_cycle(
            [(10, "yes"), (12, "no")], suspend_at=11, accept_at=12
        )
        self.assertEqual(notices, [(42, "Pomodoro Break Soon")])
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
        notices, interval = self.simulate_cycle(
            [(61, "yes")], suspend_at=65, bell_at=65
        )
        self.assertEqual(interval, (60, 65))
        self.assertEqual(notices, [(30, "Pomodoro Break Soon")])

    def test_full_break_sends_one_reminder_at_its_deadline(self):
        for completed, deadline, lock_hint in (
            (3, 70, "yes"),
            (4, 100, "yes"),
            (4, 100, "no"),
        ):
            with self.subTest(completed=completed, lock_hint=lock_hint):
                changes = [(61, "yes"), (63, ""), (65, "yes"), (deadline, lock_hint)]
                notices, interval = self.simulate_cycle(
                    changes,
                    completed=completed,
                    bell_at=deadline if lock_hint == "yes" else None,
                )
                self.assertEqual(interval, (60, deadline))
                self.assertEqual(notices, [(30, "Pomodoro Break Soon")])


class BreakReminderTests(unittest.TestCase):
    def test_only_the_hook_receives_break_completion_even_if_delivery_fails(self):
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
                    timer.run_break_finished_hook()
                message = "Break finished."
                self.assertEqual(
                    Path(f"{hook}.out").read_text().splitlines(),
                    ["1", message, "1", message],
                )
                desktop.assert_not_called()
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
            ):
                timer.run_break_finished_hook()
            self.assertIn("timed out", log.read_text())

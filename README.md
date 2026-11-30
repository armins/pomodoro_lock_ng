# Pomodoro Lock

Pomodoro Lock gives you 25 minutes of focus time, then locks your Ubuntu desktop for a 3-minute break. For work intervals longer than 30 seconds, it sends a notification 30 seconds before the break. If you unlock early, the timer asks GNOME to lock again. After four short breaks, the next break lasts five times as long. You unlock the screen yourself when the break ends.

## Get started on Ubuntu 24.04

From a terminal in your GNOME desktop session, clone the project somewhere you want to keep it. The timer uses Ubuntu's Python 3 and `loginctl`. Install `libnotify-bin` for notifications and `zenity` for the optional menu.

```bash
sudo apt install git libnotify-bin zenity
git clone https://github.com/armins/pomodoro_lock_ng.git
cd pomodoro_lock_ng
```

The included `config.ini` is ready to use. For one work interval and one break, run `python3 pomodoro_lock.py` in this terminal. Ctrl+C stops it. For recurring intervals and desktop controls, follow the service setup below.

## Create the systemd user service

Run this block **from the project directory**. It writes the timer's absolute path into your user service so systemd can find it at login.

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/pomodoro-lock.service <<EOF
[Unit]
Description=Pomodoro screen lock timer
PartOf=graphical-session.target

[Service]
ExecStart=/usr/bin/python3 "$PWD/pomodoro_lock.py"
ExecStopPost=/bin/sh -c 'echo "⏸ Paused" > /tmp/pom_status'
Restart=always
RestartSec=2

[Install]
WantedBy=graphical-session.target
EOF

systemctl --user daemon-reload
```

For the first installation, enable the service at login and start it now.

```bash
systemctl --user enable --now pomodoro-lock.service
```

The service starts at each graphical login and reads the saved timer mode. A paused timer displays **⏸ Paused** and waits for you to resume it. A running timer completes one work interval and one break, then starts the next cycle two seconds later. If you stay away past the end of a break, the indicator shows **⏸ Waiting for unlock** until you return.

If you move the checkout, rerun the unit creation block from the new directory and use the restart command below.

| Action | Command |
| --- | --- |
| Pause the timer | `./toggle_service.sh pause` |
| Resume with a fresh work interval | `./toggle_service.sh resume` |
| Restart the service after editing the timer or `config.ini` | `systemctl --user restart pomodoro-lock.service` |
| Stop now and turn off autostart | `systemctl --user disable --now pomodoro-lock.service` |

An explicit pause survives service restarts and logins. The timer stores that choice under `~/.local/state/pomodoro-lock/` (or `$XDG_STATE_HOME/pomodoro-lock/`). Restarting a running timer begins a fresh work interval.

Use `systemctl --user is-active pomodoro-lock.service` to check the service and `cat /tmp/pom_status` to see the timer. An active service can display **⏸ Paused**. The shutdown command in the unit updates the status when the service stops. If the service fails to start, its messages are available with `journalctl --user -u pomodoro-lock.service -n 20`.

## Configure work, breaks, and manual locks

In `config.ini`, `awaketime` sets the work interval and `sleeptime` sets the short break. Both accept decimal minutes and must amount to at least one second. Settings are read at the start of each cycle.

```ini
[pomodoro_lock]
awaketime=25
sleeptime=3
manual_lock_restart_percent=80
```

Locking your screen during work pauses the countdown. If you unlock at or before the cutoff, the timer resumes the remaining work time. A longer lock starts a full work interval for the selected preset and sends a desktop notification.

The cutoff is `manual_lock_restart_percent` (0–100) of the upcoming break. At the default 80%, each preset gives you the following cutoff during a normal cycle.

| Preset (work / break) | Manual lock cutoff |
| --- | --- |
| 25 min / 3 min | 2 min 24 sec |
| 50 min / 10 min | 8 min |
| 90 min / 15 min | 12 min |

Custom durations use the same calculation. When an extended break is due, the cutoff uses that longer break. For example, a 50-minute extended break in the 50/10 preset has a 40-minute cutoff. Each lock is measured separately, and a manual lock keeps your place in the short/extended break cycle.

## Desktop controls

Run `./menu.sh` to pause or resume, choose a preset (25/3, 50/10, or 90/15), or enter custom durations. From a terminal, `./set_preset.sh 50 10` saves a 50-minute work interval and 10-minute break to `config.ini`. A running timer starts the new preset immediately. A paused timer uses it when you resume.

To open the menu from GNOME's app search, create a launcher from the project directory, then search for **Pomodoro Lock**.

```bash
mkdir -p ~/.local/share/applications
cat > ~/.local/share/applications/pomodoro-lock.desktop <<EOF
[Desktop Entry]
Type=Application
Name=Pomodoro Lock
Exec="$PWD/menu.sh"
Icon=alarm-symbolic
Terminal=false
Categories=Utility;
EOF
```

For a pause/resume shortcut, open **Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts**. Add **Toggle Pomodoro Lock**, paste the path printed by `realpath ./toggle_service.sh` as the command (quote it if it contains spaces), and assign **Ctrl+Alt+P**. If you move the checkout, recreate the launcher and update the shortcut path.

For a top-bar countdown, open **Extension Manager** (available with `sudo apt install gnome-shell-extension-manager`) and install **Executor** from its Browse tab. In Executor's preferences, add the following command and set its interval to one second. It shows 🍅 during work, 🔒 during breaks, and ⏸ when paused. [Executor](https://github.com/raujonas/executor)

```sh
cat /tmp/pom_status 2>/dev/null || echo "⏸ Paused"
```

The status and break counter use shared paths under `/tmp`. This setup assumes one desktop user running Pomodoro Lock per machine.

## Standalone timer

To use the timer independently of the installed service, first run `systemctl --user stop pomodoro-lock.service`. From the project directory, `python3 pomodoro_lock.py` or `uv run pomodoro_lock.py` runs one cycle in the foreground and honors the saved pause setting.

| Standalone action | Command |
| --- | --- |
| Start a fresh cycle in the background | `./toggle_pomodoro.py on` |
| Pause it | `./toggle_pomodoro.py off` |
| Pause for 10 minutes, then start a fresh cycle | `./toggle_pomodoro.py sleep 10` |

Keep the sleep command running until the delay expires. To return to service-managed cycles, run `./toggle_pomodoro.py off`, then `./toggle_service.sh resume`.

## Optional lock and unlock hooks

The timer handles screen locking itself. A fresh clone includes the bundled `start_task/` directory. **Create `lock_task/` only if you want to run a custom script when the screen locks.** The monitor skips missing hook directories.

From the project directory, run `mkdir -p lock_task`, save your script as `lock_task/on_lock`, and run `chmod +x lock_task/on_lock`. For an unlock hook, use `mkdir -p unlock_task` and put an executable named `on_unlock` there. Use filenames without a `.sh` extension so Ubuntu's `run-parts` picks them up.

Run `./monitor_screen_locks` in a separate terminal to activate the hooks. Its bundled startup hook resets the extended-break counter each time the monitor starts. Leave it running to receive lock and unlock events. Ctrl+C stops it.

## Remove the desktop setup

```bash
systemctl --user disable --now pomodoro-lock.service
rm -f ~/.config/systemd/user/pomodoro-lock.service ~/.local/share/applications/pomodoro-lock.desktop
systemctl --user daemon-reload
```

Remove the keyboard shortcut in GNOME Settings and the countdown command in Executor if you added them.

## Credits and license

Joshua Ferguson created Pomodoro Lock. Armin Schreger maintains this version. The screen-lock monitor draws on hashbrown's shell script, and Jacob Vlijm's timer inspired the Python implementation. [Original project](https://github.com/skewballfox/pomodoro_lock) · [Screen-lock monitor](https://superuser.com/questions/662974/logging-lock-screen-events) · [Timer inspiration](https://askubuntu.com/questions/696620/a-timer-that-automatically-locks-the-screen-to-take-a-break-away-from-the-comput)

Pomodoro Lock is available under the [MIT License](license.md).

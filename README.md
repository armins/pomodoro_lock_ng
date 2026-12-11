# Pomodoro Lock

Pomodoro Lock gives you 25 minutes of focus time, then locks your Ubuntu desktop once for a 5-minute break. It warns you 30 seconds beforehand for work intervals longer than 30 seconds. If the screen is still locked when the break ends, your desktop bell sounds once. Unlock whenever you're ready. For a reminder on your phone when the break ends, see [Break reminders on your phone](#break-reminders-on-your-phone).

**After a scheduled break, unlock once.** Even if you unlock early, a dialog asks **“Start a 25-minute work interval?”** using your configured duration. Choose **Start timer** for a fresh interval. **Stay paused** is the default. Closing the dialog also leaves the timer paused. You can resume later with your shortcut or `./toggle_service.sh resume`. Restarting the service during a break leaves it paused.

After four completed short breaks, the next break lasts four times as long. With the Classic preset, that means four 5-minute breaks followed by one 20-minute break. If you leave the extended break early, it remains due. If the computer sleeps through the end of a break, the timer sends the reminder when it wakes.

## Get started on Ubuntu 24.04

From a terminal in your GNOME desktop session, clone the project somewhere you want to keep it. The timer uses Ubuntu's Python 3 and `loginctl`. Install `libnotify-bin` for notifications, `gnome-session-canberra` for the break bell, and `zenity` for the menu and the post-break prompt.

```bash
sudo apt install git libnotify-bin gnome-session-canberra zenity
git clone https://github.com/armins/pomodoro_lock_ng.git
cd pomodoro_lock_ng
```

Run `python3 pomodoro_lock.py` for one work interval and break. Ctrl+C stops it. The first work interval or preset selection creates `config.ini` from the included `config.ini.example` if needed. To customize the defaults before starting, run `cp -n config.ini.example config.ini` and `vim config.ini`. Git ignores your local settings. For a timer you can start or resume from a keyboard shortcut, follow the service setup below.

If you're upgrading from a version that tracked `config.ini` and have local edits, save a copy outside the checkout before pulling. Restore those settings to `config.ini` after the update.

## Create the systemd user service

Run this block **from the project directory**. It writes the timer's absolute path into your user service so your keyboard shortcut can start it on demand.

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

Leave the service disabled at login. After a reboot the timer stays idle, even if a work interval was running before shutdown. If you previously enabled autostart, run `systemctl --user disable --now pomodoro-lock.service` once to stop the current timer and remove it from login startup.

Start a fresh interval when you're ready. You can also use **Ctrl+Alt+P** once you've set up the shortcut.

```bash
./toggle_service.sh resume
```

When work time runs out, the timer saves the paused mode before requesting the screen lock. The indicator shows the countdown during the break and **⏸ Paused** afterwards. You can return to your desktop and choose when to start the next work interval.

If you move the checkout, rerun the unit creation block from the new directory and use the restart command below.

| Action | Command |
| --- | --- |
| Pause the timer | `./toggle_service.sh pause` |
| Resume with a fresh work interval | `./toggle_service.sh resume` |
| Start the break that's due, in any timer state | `./toggle_service.sh break-now` |
| Restart an active service after editing the timer or `config.ini` | `systemctl --user try-restart pomodoro-lock.service` |
| Stop the service now | `systemctl --user stop pomodoro-lock.service` |

A pause survives service restarts and logins. The timer stores that choice under `~/.local/state/pomodoro-lock/` (or `$XDG_STATE_HOME/pomodoro-lock/`). Restarting the service during work begins a fresh work interval and loads the current code immediately.

Use `systemctl --user is-active pomodoro-lock.service` to check the service and `cat /tmp/pom_status` to see the timer. An active service can display **⏸ Paused**. The shutdown command in the unit updates the status when the service stops. If the service fails to start, its messages are available with `journalctl --user -u pomodoro-lock.service -n 20`.

## Configure work, breaks, and manual locks

In `config.ini`, `awaketime` sets the work interval and `sleeptime` sets the short break. Both accept decimal minutes and must amount to at least one second. Settings are read at the start of each cycle.

```ini
[pomodoro_lock]
awaketime=25
sleeptime=5
manual_lock_restart_percent=80
flash_before_lock=false
prompt_on_unlock=false
prompt_on_all_workspaces=false
```

GNOME reports whether the screen is locked. Pomodoro Lock knows when it requested a scheduled lock itself, so it can decide what to do on unlock from the timer’s state alone.

| What happened before you unlocked? | What happens next? |
| --- | --- |
| You locked the screen during a work interval. | The countdown resumes if the lock lasted at most the manual-lock cutoff. A longer lock starts a fresh interval. Neither asks for confirmation. |
| You chose **Start Pomodoro Break Now**. | The timer locks for the full short or extended break that's due. Completing it counts toward the break cycle. Unlocking offers **Start timer / Stay paused**. |
| Pomodoro Lock locked the screen for a scheduled break. | It asks **Start timer / Stay paused** once, even if you unlock early. This also works with `prompt_on_unlock=false`. |
| The timer was already paused and listening when you locked the screen. | With `prompt_on_unlock=true`, it asks whether to start a timer. Choosing **Stay paused** leaves it listening for the next lock and unlock. |

To enable the idle prompt, set `prompt_on_unlock=true` in `config.ini`. If the service is stopped, run `./toggle_service.sh pause` to start it in listening mode. If it is already paused, restart it to reload the setting.

To see the same start-timer dialog on every GNOME workspace, set `prompt_on_all_workspaces=true` in `config.ini` and enable the bundled [Break Display extension](#optional-screen-flash-and-lock-screen-countdown). This applies to both the scheduled-break and idle prompts. Set it to `false` for standard window placement. The timer reads this option when it opens a prompt.

For this behavior after every login, add the absolute path to `toggle_service.sh` followed by `pause` to Ubuntu's **Startup Applications**. That starts the listener paused and waits for a screen lock and unlock before asking. A stopped service cannot observe unlocks.

A manual lock pauses the work countdown. If a long lock starts a fresh interval, you get a desktop notification. After a confirmed manual unlock, you always get at least 30 seconds before the timer can lock the screen, even if the countdown had only one second left.

The cutoff is `manual_lock_restart_percent` (0–100) of the upcoming break. At the default 80%, each preset gives you the following cutoff during a normal cycle.

| Preset (work / break) | Manual lock cutoff |
| --- | --- |
| 25 min / 5 min | 4 min |
| 50 min / 10 min | 8 min |
| 90 min / 15 min | 12 min |

Custom durations use the same calculation. When an extended break is due, the cutoff uses that longer break. For example, the Classic preset’s 20-minute extended break has a 16-minute cutoff. Each lock is measured separately, and a manual lock keeps your place in the short/extended break cycle.

### Optional screen flash and lock-screen countdown

On Ubuntu 24.04 with GNOME Shell 46, the included **Pomodoro Lock Break Display** extension shows the remaining scheduled break time beneath the lock-screen clock. Wake the display to see it. The countdown disappears when the break ends and is hidden on the password prompt.

Run these commands from the project directory to install the extension for your user.

```sh
ext_dir="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/break-display@pomodoro-lock"
install -d "$ext_dir"
install -m 644 gnome-extension/extension.js gnome-extension/metadata.json "$ext_dir/"
```

Log out and back in so GNOME discovers the extension, then run `gnome-extensions enable break-display@pomodoro-lock`.

The countdown works with the flash turned off. To opt in to a single amber pulse across your displays when the 30-second warning appears, set `flash_before_lock=true` in `config.ini` before starting your next work interval. Set it back to `false` to keep just the usual notification.

## Break reminders on your phone

To receive **“Break finished.”** on your phone when a short or extended break finishes, install an executable named `break-finished` in `$XDG_CONFIG_HOME/pomodoro-lock/` (default `~/.config/pomodoro-lock/`). The timer passes the text as its first argument and allows one delivery attempt of up to 15 seconds. An early unlock skips the reminder. The timer runs this hook directly, so it works without the optional screen-lock monitor.

From the project directory, prepare the private settings directory. Choose one delivery method below. Installing a hook replaces the current `break-finished` script, so save a copy first if you customized it.

```sh
hook_dir="${XDG_CONFIG_HOME:-$HOME/.config}/pomodoro-lock"
install -d -m 700 "$hook_dir"
```

### Pushover on iPhone

Sign in to Pushover on your iPhone and allow notifications. Register an application named **Pomodoro Lock** to get its API token. Your existing user key identifies the recipient. [Register a Pushover application](https://pushover.net/apps/build) · [Pushover Message API](https://pushover.net/api)

```sh
(umask 077 && touch "$hook_dir/pushover.conf")
vim "$hook_dir/pushover.conf"
```

Save these two lines with your own values in the private file.

```text
data-urlencode = "user=YOUR_USER_KEY"
data-urlencode = "token=YOUR_APPLICATION_API_TOKEN"
```

```sh
install -m 700 examples/pushover.sh "$hook_dir/break-finished"
```

### Matrix

Create a private room, invite a separate sender account, and have that account join. On your phone, enable push notifications and set the room to **All messages**. Both Matrix examples send directly to your homeserver without Hookshot.

#### Encrypted Matrix room

Install `matrix-commander` and log in as the sender. When prompted for a default room, enter the reminder room's internal ID from its settings. During verification, initiate emoji verification from a trusted Matrix client and confirm the match. Keep the credentials and encryption store together across timer runs. [matrix-commander setup and verification](https://github.com/8go/matrix-commander#usage)

```sh
sudo apt install pipx libolm-dev
pipx install matrix-commander
(
    umask 077
    cd "$hook_dir" || exit 1
    "$HOME/.local/bin/matrix-commander" --credentials matrix-credentials.json --store matrix-store --login password &&
        "$HOME/.local/bin/matrix-commander" --credentials matrix-credentials.json --store matrix-store --verify emoji
)
install -m 700 examples/matrix-encrypted.sh "$hook_dir/break-finished"
```

#### Unencrypted Matrix room

The Python example sends an ordinary text message over HTTPS. Create the private settings file below, then use an editor to enter your homeserver's client API hostname, the internal room ID and an access token for the sender account. Keep that session signed in. [Matrix send-event API](https://spec.matrix.org/latest/client-server-api/#put_matrixclientv3roomsroomidsendeventtypetxnid)

```sh
(umask 077 && touch "$hook_dir/matrix.json")
vim "$hook_dir/matrix.json"
```

```json
{
  "server": "matrix.example.org",
  "room_id": "!your-room:example.org",
  "access_token": "your-sender-access-token"
}
```

```sh
install -m 700 examples/matrix-unencrypted.py "$hook_dir/break-finished"
```

For any of these hooks, run `"$hook_dir/break-finished" "Test break reminder"` to send a test message to your phone. The timer picks up the hook on the next completed break. To turn off phone reminders, remove `"$hook_dir/break-finished"`.

## Desktop controls

Run `./menu.sh` to pause or resume, choose a preset (25/5, 50/10, or 90/15), or enter custom durations. From a terminal, `./set_preset.sh 50 10` saves a 50-minute work interval and 10-minute break to `config.ini`. A running timer starts the new preset immediately. A paused timer uses it when you resume.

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

Add a second custom shortcut named **Start Pomodoro Break Now**. Use the same absolute script path followed by `break-now`, and choose a key combination such as **Ctrl+Alt+B**. Press it while working, paused, or at the start-timer prompt to lock the screen and start the break that's due. If the service is stopped, the shortcut starts it directly in break mode. Pressing it during a break restarts the full countdown. Only a completed break advances the counter.

For a top-bar countdown, open **Extension Manager** (available with `sudo apt install gnome-shell-extension-manager`) and install **Executor** from its Browse tab. In Executor's preferences, add the following command and set its interval to one second. It shows 🍅 during work, 🔒 during breaks, and ⏸ when paused. [Executor](https://github.com/raujonas/executor)

```sh
cat /tmp/pom_status 2>/dev/null || echo "⏸ Paused"
```

The status and break counter use shared paths under `/tmp`. This setup assumes one desktop user running Pomodoro Lock per machine.

## Standalone timer

To use the timer independently of the installed service, first run `systemctl --user stop pomodoro-lock.service`. From the project directory, `python3 pomodoro_lock.py` or `uv run pomodoro_lock.py` runs in the foreground, honors the saved pause setting, and offers another cycle after each scheduled break.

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

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

export default class BreakDisplay extends Extension {
    enable() {
        this._status = Gio.File.new_for_path('/tmp/pom_status');
        this._warning = Gio.DBus.session.signal_subscribe(
            null, 'org.pomodoro.Lock', 'BreakWarning', '/org/pomodoro/Lock',
            null, Gio.DBusSignalFlags.NONE, () => this._flash());
        this._map = global.window_manager.connect('map', (_manager, actor) => {
            const window = actor.meta_window;
            if (window.get_title() === 'Pomodoro Lock — Start timer' &&
                window.get_wm_class()?.toLowerCase() === 'zenity')
                window.stick();
        });
        this._mode = Main.sessionMode.connect('updated', () => this._syncMode());
        this._syncMode();
    }

    _flash() {
        if (Main.sessionMode.isLocked || this._overlay)
            return;
        const overlay = new St.Widget({
            reactive: false, width: global.stage.width, height: global.stage.height,
            style: 'background-color: rgba(255, 195, 85, 0.38);',
        });
        Main.uiGroup.add_child(overlay);
        this._overlay = overlay;
        overlay.connect('destroy', () => { this._overlay = null; });
        overlay.ease({opacity: 0, duration: 650, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => overlay.destroy()});
    }

    _syncMode() {
        if (Main.sessionMode.currentMode === 'unlock-dialog') {
            if (!this._tick) {
                this._update();
                this._tick = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
                    this._update();
                    return GLib.SOURCE_CONTINUE;
                });
            }
        } else {
            this._stopCountdown();
        }
    }

    _update() {
        const clock = Main.screenShield?._dialog?._clock;
        if (!clock || this._reading)
            return;
        if (!this._label) {
            this._label = new St.Label({
                style_class: 'unlock-dialog-clock-date', x_align: Clutter.ActorAlign.CENTER,
                visible: false,
            });
            this._label.connect('destroy', () => { this._label = null; });
            clock.add_child(this._label);
        }
        const label = this._label;
        // The timer also publishes this file for the top bar. Only display its break time.
        const path = this._status.get_path();
        if (GLib.file_test(path, GLib.FileTest.IS_SYMLINK) ||
            !GLib.file_test(path, GLib.FileTest.IS_REGULAR)) {
            label.hide();
            return;
        }
        const cancel = new Gio.Cancellable();
        this._reading = cancel;
        this._status.read_async(GLib.PRIORITY_DEFAULT, cancel, (file, result) => {
            let stream;
            let match;
            try {
                stream = file.read_finish(result);
                if (stream.query_info('standard::type', cancel).get_file_type() === Gio.FileType.REGULAR) {
                    const bytes = stream.read_bytes(48, cancel).get_data();
                    match = /^🔒 (\d{2,}:\d{2})$/.exec(new TextDecoder().decode(bytes));
                }
            } catch {
                // A missing status file or a cancelled read has nothing to display.
            } finally {
                stream?.close(null);
            }
            if (this._reading !== cancel)
                return;
            this._reading = null;
            if (label === this._label) {
                if (match)
                    label.text = `Break remaining  ${match[1]}`;
                label.visible = Boolean(match);
            }
        });
    }

    _stopCountdown() {
        if (this._tick)
            GLib.Source.remove(this._tick);
        this._tick = 0;
        this._reading?.cancel();
        this._reading = null;
        this._label?.destroy();
    }

    disable() {
        global.window_manager.disconnect(this._map);
        Main.sessionMode.disconnect(this._mode);
        Gio.DBus.session.signal_unsubscribe(this._warning);
        this._stopCountdown();
        this._overlay?.destroy();
    }
}

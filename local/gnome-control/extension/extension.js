// The shell owns the confirmation UI. No D-Bus method can approve a request
// or inject input. Stop also expires when the client disappears.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const IFACE = 'org.gnome.Shell.Extensions.DeskDive';
const XML = `<node><interface name="${IFACE}">
<method name="Call"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
</interface></node>`;

function at(x, y) {
    for (let a = global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y); a; a = a.get_parent()) {
        if (a instanceof Meta.WindowActor)
            return a.get_meta_window();
    }
    return null;
}

function button(label, color) {
    return new St.Button({label, reactive: true, can_focus: false,
        style: `background-color: ${color}; color: white; font-weight: bold; border-radius: 8px; padding: 9px 14px;`});
}

export default class DeskDive extends Extension {
    enable() {
        this._api = Gio.DBusExportedObject.wrapJSObject(XML, this);
        this._api.export(Gio.DBus.session, '/org/gnome/Shell/Extensions/DeskDive');
    }

    disable() {
        this._close();
        this._api.unexport();
        this._api = null;
    }

    _close() {
        this._owner = null;
        this._approval = null;
        this._pressed = null;
        this._review = false;
        this._bar?.destroy();
        this._marker?.destroy();
        this._marker = this._bar = null;
        if (this._timer) GLib.source_remove(this._timer);
        this._timer = 0;
    }

    _open(owner, index) {
        if (this._owner) throw Error('DeskDive ist bereits aktiv.');
        const m = Main.layoutManager.monitors[index];
        if (!m) throw Error('Kein Monitor.');
        this._owner = owner;
        this._monitor = m;
        this._bar = new St.BoxLayout({style: 'background-color: #20232b; padding: 10px; spacing: 10px; border-radius: 14px; border: 1px solid #788391;'});
        this._label = new St.Label({text: 'DeskDive', y_align: Clutter.ActorAlign.CENTER,
            style: 'color: white; font-size: 15px; padding: 6px;'});
        this._approve = button('Strg + Klick · Einmal erlauben', '#12664a');
        this._approve.hide();
        // St.Button uses a gesture on GNOME 51. A click is only a candidate:
        // the portal owner independently checks physical Ctrl and evdev timing.
        this._approve.connect('clicked', () => {
            const [x,y,mods] = global.get_pointer();
            const now = GLib.get_monotonic_time();
            if (!this._review || now - this._shown < 400000 ||
                !this._approve.contains(global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y)))
                return;
            if (!(mods & Clutter.ModifierType.CONTROL_MASK)) {
                this._approve.label = 'Bitte Strg halten und klicken';
                return;
            }
            this._approval = {time:now};
            this._review = false;
            this._approve.hide();
            this._label.text = 'DeskDive   ·   Strg loslassen';
        });
        const stop = button('Stopp', '#ba3042');
        stop.connect('clicked', () => this._close());
        for (const w of [this._label, this._approve, stop]) this._bar.add_child(w);
        this._marker = new St.Widget({width: 32, height: 32, reactive: false,
            style: 'border: 3px solid #ff503e; border-radius: 16px;'});
        this._marker.hide();
        Main.layoutManager.addTopChrome(this._marker);
        Main.layoutManager.addTopChrome(this._bar);
        this._show('Bereit   ·   Esc pausiert, zweimal Esc beendet');
        this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
            if (GLib.get_monotonic_time() > this._expires || !this._valid()) {
                this._timer = 0;
                this._close();
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
    }

    _valid() {
        return !Main.sessionMode.isLocked && !Main.overview.visible &&
            Main.layoutManager.monitors.includes(this._monitor);
    }

    _show(text, point = null) {
        this._approval = this._pressed = null;
        this._label.text = 'DeskDive   ·   ' + text;
        this._approve.visible = this._review;
        this._marker.visible = !!point;
        if (point) this._marker.set_position(point[0]-16, point[1]-16);
        const m = this._monitor;
        const width = this._bar.get_preferred_width(-1)[1];
        const height = this._bar.get_preferred_height(width)[1];
        if (width > m.width || height > m.height) throw Error('Prüfleiste zu groß.');
        this._bar.set_position(m.x + Math.floor((m.width-width)/2),
            point && point[1] < m.y + height + 80 ? m.y+m.height-height-40 : m.y+40);
        this._bar.show();
        this._shown = GLib.get_monotonic_time();
    }

    _call(owner, r) {
        const monitors = Main.layoutManager.monitors.map(({x,y,width,height}) => [x,y,width,height]);
        if (r.op === 'monitors') return {monitors};
        if (r.op === 'open') this._open(owner, r.index);
        if (this._owner !== owner || !this._valid()) throw Error('Steuerung gestoppt.');
        this._expires = GLib.get_monotonic_time() + 3000000;
        if (r.op === 'stop') { this._close(); return {}; }
        if (r.op === 'hide') { this._bar.hide(); this._marker.hide(); }
        if (r.op === 'show' || r.op === 'review') {
            this._review = r.op === 'review';
            this._show(r.text, r.point);
        }
        const win = r.point ? at(...r.point) : global.display.focus_window;
        const f = win?.get_frame_rect();
        const approval = this._approval;
        if (r.op === 'poll') this._approval = null;
        const [px,py,mods] = global.get_pointer();
        return {approval: r.op === 'poll' ? approval : null, pointer:[px,py], mods,
            target: win ? win.get_stable_sequence() : null,
            app: win?.get_wm_class() ?? '', rect: f ? [f.x,f.y,f.width,f.height] : null,
            pid: win?.get_pid(), monitor: win?.get_monitor(), visible: this._bar.visible && this._bar.mapped,
            modal: Main.modalCount > 0 || !!global.stage.get_key_focus()};
    }

    CallAsync([data], invocation) {
        const owner = invocation.get_sender();
        try {
            const result = this._call(owner, JSON.parse(data));
            invocation.return_value(new GLib.Variant('(s)', [JSON.stringify(result)]));
        } catch (e) {
            if (this._owner === owner) this._close();
            invocation.return_dbus_error(IFACE + '.Stopped', String(e));
        }
    }
}

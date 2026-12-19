"""One temporary GNOME RemoteDesktop + ScreenCast session. No restore token."""

import json
import time

import gi

gi.require_version("Xdp", "1.0")
gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gst, GstApp, Xdp  # noqa: F401

from guard import Guard

Gst.init(None)
DEVICES = Xdp.DeviceType.POINTER | Xdp.DeviceType.KEYBOARD


def pump():
    context = GLib.MainContext.default()
    for _ in range(24):
        if not context.iteration(False):
            break


class Portal:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.session = self.guard = self.pipeline = None
        self.opened = self.revoked = False
        self.held = []
        self.last = 0

    def hud(self, op, **args):
        data = GLib.Variant("(s)", (json.dumps(dict(op=op, **args)),))
        result = self.bus.call_sync(
            "org.gnome.Shell",
            "/org/gnome/Shell/Extensions/DeskDive",
            "org.gnome.Shell.Extensions.DeskDive",
            "Call",
            data,
            None,
            Gio.DBusCallFlags.NONE,
            1200,
            None,
        )
        return json.loads(result.unpack()[0])

    def open(self):
        monitors = self.hud("monitors")["monitors"]
        portal = Xdp.Portal.new()
        cancel = Gio.Cancellable.new()

        def request(begin, finish):
            replies = []
            begin(cancel, lambda obj, result: replies.append(result))
            end = time.monotonic() + 90
            while not replies:
                pump()
                if time.monotonic() > end:
                    cancel.cancel()
                    raise TimeoutError("Zeitüberschreitung bei der GNOME-Freigabe.")
                time.sleep(0.01)
            return finish(replies[0])

        self.session = request(
            lambda c, cb: portal.create_remote_desktop_session(
                DEVICES,
                Xdp.OutputType.MONITOR,
                Xdp.RemoteDesktopFlags(0),
                Xdp.CursorMode.HIDDEN,
                c,
                cb,
            ),
            portal.create_remote_desktop_session_finish,
        )
        self.session.connect("closed", lambda *_: setattr(self, "revoked", True))
        request(
            lambda c, cb: self.session.start(None, c, cb), self.session.start_finish
        )
        if self.session.get_devices() & DEVICES != DEVICES:
            raise RuntimeError("Maus und Tastatur wurden nicht freigegeben.")
        streams = self.session.get_streams().unpack()
        if len(streams) != 1:
            raise RuntimeError("Bitte genau einen Monitor freigeben.")
        self.node, props = streams[0]
        if props.get("source_type", 1) != 1:
            raise RuntimeError("Bitte einen Monitor auswählen.")
        self.rect = [*props["position"], *props["size"]]
        if self.rect not in monitors:
            raise RuntimeError(f"Monitorzuordnung unbekannt: {self.rect} / {monitors}")
        self.index = monitors.index(self.rect)
        self.guard = Guard()
        self.hud("open", index=self.index)
        self.opened = True
        self.last = time.monotonic()
        fd = self.session.open_pipewire_remote()
        if fd < 0:
            raise RuntimeError("Kein PipeWire-Zugriff.")
        self.fd = fd
        selector = (
            f"target-object={int(props['pipewire-serial'])}"
            if "pipewire-serial" in props
            else f"path={int(self.node)}"
        )
        self.pipeline = Gst.parse_launch(
            f"pipewiresrc fd={fd} {selector} keepalive-time=150 ! videorate drop-only=true max-rate=8 ! video/x-raw,framerate=8/1 ! videoconvert ! video/x-raw,format=RGB ! appsink name=frames sync=false max-buffers=1 drop=true"
        )
        self.sink = self.pipeline.get_by_name("frames")
        self.pipeline.set_state(Gst.State.PLAYING)
        self.dimensions = None
        self.sample(5)

    def check(self, **args):
        pump()
        if self.revoked or time.monotonic() - self.last > 120:
            raise RuntimeError("Freigabe ist beendet.")
        self.guard.drain()
        info = self.hud("poll", **args)
        if self.pipeline:
            msg = self.pipeline.get_bus().pop_filtered(
                Gst.MessageType.ERROR | Gst.MessageType.EOS
            )
            if msg:
                raise RuntimeError("Bildschirmübertragung ist beendet.")
        return info

    def sample(self, timeout=1.5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.check()
            sample = self.sink.try_pull_sample(25 * Gst.MSECOND)
            if sample:
                caps = sample.get_caps().get_structure(0)
                size = (caps.get_value("width"), caps.get_value("height"))
                if self.dimensions and size != self.dimensions:
                    raise RuntimeError("Bildschirmgröße geändert.")
                self.dimensions = size
                return sample
        raise RuntimeError("Kein frisches Monitorbild.")

    def release(self):
        while self.held:
            fn, args, state = self.held.pop()
            fn(*args, state)

    def close(self):
        try:
            self.release()
        finally:
            if self.session:
                self.session.close()
                self.session = None
            if self.guard:
                self.guard.close()
            if self.opened:
                try:
                    self.hud("stop")
                except GLib.Error:
                    pass
                self.opened = False
            if self.pipeline:
                self.pipeline.set_state(Gst.State.NULL)
                self.pipeline = None

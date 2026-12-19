"""One reviewed action at a time, addressed in the approved monitor image."""

import base64
import io
import math
import time
import unicodedata

from PIL import Image

from portal import Gdk, Portal, Xdp

KEYS = {
    "Enter": "Return",
    "Tab": "Tab",
    "Escape": "Escape",
    "Backspace": "BackSpace",
    "Delete": "Delete",
    "Space": "space",
    "Home": "Home",
    "End": "End",
    "Left": "Left",
    "Right": "Right",
    "Up": "Up",
    "Down": "Down",
    "PageUp": "Page_Up",
    "PageDown": "Page_Down",
}
ACTIONS = ("move", "click", "right_click", "scroll", "type", "key")


class Interrupted(RuntimeError):
    pass


def validate(args):
    kind = args.get("action")
    if kind not in ACTIONS:
        raise ValueError("Aktion unbekannt.")
    fields = {"action", "image"}
    if kind in ACTIONS[:4]:
        fields.update(("x", "y"))
        if not all(type(args.get(k)) is int for k in ("x", "y")):
            raise ValueError("Bildkoordinaten fehlen.")
    if kind == "scroll":
        fields.add("steps")
        if type(args.get("steps")) is not int or not 1 <= abs(args["steps"]) <= 6:
            raise ValueError("Ein bis sechs Schritte scrollen.")
    if kind == "key":
        fields.add("key")
        if args.get("key") not in KEYS:
            raise ValueError("Taste nicht unterstützt.")
    if kind == "type":
        fields.add("text")
        text = args.get("text")
        if (
            not isinstance(text, str)
            or not 1 <= len(text) <= 80
            or any(
                not c.isprintable() or unicodedata.bidirectional(c) in ("R", "AL", "AN")
                for c in text
            )
        ):
            raise ValueError(
                "Maximal 80 sichtbare Zeichen in einer Zeile, ohne Steuerzeichen."
            )
    if set(args) != fields or not isinstance(args["image"], str):
        raise ValueError("Falsche Parameter.")


class Control(Portal):
    def __init__(self):
        super().__init__()
        self.image = None
        self.test_pid = None

    def snapshot(self):
        self.image = None
        self.captured = self.hud("hide")
        try:
            self.sink.try_pull_sample(0)
            self.sample()
            s = self.sample()
            buf = s.get_buffer()
            raw = buf.extract_dup(0, buf.get_size())
            w, h = self.dimensions
            im = Image.frombytes("RGB", (w, h), raw, "raw", "RGB", (w * 3 + 3) & ~3)
            im.thumbnail((1568, 882))
            self.preview = im.size
            out = io.BytesIO()
            im.save(out, "JPEG", quality=87)
            return base64.b64encode(out.getvalue()).decode()
        finally:
            self.hud("show", text="Vorschau   ·   Keine Eingabe")

    def target(self, args):
        if "x" not in args:
            return None
        x, y = args["x"], args["y"]
        w, h = self.preview
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError("Ziel außerhalb des Bildes.")
        ox, oy, rw, rh = self.rect
        return [ox + int((x + 0.5) * rw / w), oy + int((y + 0.5) * rh / h)]

    def allowed(self, info):
        if info["modal"] or info["monitor"] != self.index or not info["target"]:
            raise Interrupted("Ziel ist kein freigegebenes Anwendungsfenster.")
        if self.test_pid and info["pid"] != self.test_pid:
            raise Interrupted("Testfenster ist nicht aktiv.")

    def review(self, description, point):
        self.image = None
        if self.guard.paused:
            raise Interrupted("Aktion pausiert.")
        with self.guard.lock:
            self.guard.confirm = None
            self.guard.pressed.clear()
        self.hud("show", text="Ziel prüfen", point=point)
        time.sleep(0.12)
        info = self.check(point=point)
        self.allowed(info)
        if point is None and any(
            info[k] != self.captured[k] for k in ("target", "rect")
        ):
            raise Interrupted("Fokus seit der Aufnahme geändert.")
        self.focus = info["target"]
        self.bounds = info["rect"]
        self.point = point
        self.hud("review", text=info["app"][:36] + "   ·   " + description, point=point)
        start = time.monotonic()
        approved = False
        released = 0
        while time.monotonic() - start < 65:
            info = self.check(point=point)
            if self.guard.paused:
                raise Interrupted("Escape · Aktion verworfen.")
            if info["approval"]:
                self.guard.drain()
                approved = self.guard.approved(info["approval"], start)
                if not approved:
                    raise Interrupted("Keine physische Bestätigung erkannt.")
            if approved and not self.guard.ctrl and not info["mods"] & 0x1FFF & ~18:
                if not released:
                    released = time.monotonic()
                    self.hud(
                        "show", text="Bitte Maus und Tastatur loslassen", point=point
                    )
                if time.monotonic() - released > 4:
                    raise Interrupted("Eingaben nicht beendet.")
                if time.monotonic() - max(released, self.guard.activity) < 0.55:
                    time.sleep(0.025)
                    continue
                self.arm = time.monotonic()
                self.hud(
                    "show",
                    text="Aktiv   ·   Eingreifen oder Esc zum Pausieren",
                    point=point,
                )
                self.sink.try_pull_sample(0)
                self.sample()
                self.safe()
                return
            time.sleep(0.02)
        raise Interrupted("Bestätigung abgelaufen.")

    def safe(self):
        info = self.check(point=self.point)
        self.guard.drain()
        self.allowed(info)
        if (
            not info["visible"]
            or info["target"] != self.focus
            or info["rect"] != self.bounds
        ):
            raise Interrupted("Zielfenster oder Stopp-Leiste geändert.")
        if time.monotonic() - self.arm > 6:
            raise Interrupted("Zeitfenster für Eingabe abgelaufen.")
        if (
            self.guard.paused
            or self.guard.activity > self.arm
            or info["mods"] & 0x1FFF & ~18
        ):
            raise Interrupted("Manuelle Übernahme · Aktion abgebrochen.")
        return info

    def move(self):
        x, y = self.point
        ox, oy, w, h = self.rect
        fw, fh = self.dimensions
        self.safe()
        self.session.pointer_position(
            self.node, (x - ox + 0.5) * fw / w, (y - oy + 0.5) * fh / h
        )
        end = time.monotonic() + 0.45
        while time.monotonic() < end:
            time.sleep(0.015)
            info = self.safe()
            if math.dist(info["pointer"], self.point) <= 2:
                return
        raise Interrupted("Mausposition stimmt nicht. Kein Klick ausgeführt.")

    def tap(self, fn, args, states):
        self.safe()
        self.held.append((fn, args, states.RELEASED))
        try:
            fn(*args, states.PRESSED)
        finally:
            self.release()

    def perform(self, args):
        kind = args["action"]
        if self.point:
            self.move()
        if kind in ("click", "right_click"):
            self.tap(
                self.session.pointer_button,
                (272 if kind == "click" else 273,),
                Xdp.ButtonState,
            )
        if kind == "scroll":
            self.safe()
            self.session.pointer_axis(False, 0.0, 40.0 * args["steps"])
            self.session.pointer_axis(True, 0.0, 0.0)
        if kind in ("key", "type"):
            symbols = (
                [Gdk.keyval_from_name(KEYS[args["key"]])]
                if kind == "key"
                else [Gdk.unicode_to_keyval(ord(c)) for c in args["text"]]
            )
            for sym in symbols:
                self.tap(self.session.keyboard_key, (True, sym), Xdp.KeyState)
                time.sleep(0.025)

    def act(self, args):
        validate(args)
        if self.image != args["image"] or time.monotonic() - self.last > 60:
            raise ValueError("Neue, freigegebene Aufnahme erforderlich.")
        point = self.target(args)
        kind = args["action"]
        desc = {
            "click": "Linksklick",
            "right_click": "Rechtsklick",
            "move": "Maus bewegen",
            "scroll": f"Scrollen: {args.get('steps')}",
            "type": f"Schreiben: „{args.get('text')}“",
            "key": f"Taste: {args.get('key')}",
        }[kind]
        self.review(desc, point)
        self.perform(args)
        self.last = time.monotonic()
        self.hud("show", text="Fertig   ·   Keine weitere Aktion freigegeben")

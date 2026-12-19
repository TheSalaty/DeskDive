"""Interactive GNOME smoke test. Only act in this process's disposable window."""

import os
import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from control import Control, Interrupted


def main():
    GLib.set_prgname("deskdive-test")
    c = Control()
    c.test_pid = os.getpid()
    win = Gtk.Window(title="DeskDive · Lokaler Eingabetest")

    def cancel(*_):
        c.revoked = True
        return False

    win.connect("close-request", cancel)
    entry = Gtk.Entry()
    entry.set_placeholder_text("Testfeld · Hier wird nur „DeskDive 42“ geschrieben.")
    entry.set_size_request(540, 80)
    label = Gtk.Label(
        label="Für den Test oben Strg halten, auf „Einmal erlauben“ klicken und Strg loslassen."
    )
    label.set_valign(Gtk.Align.START)
    label.set_margin_top(180)
    layer = Gtk.Overlay()
    area = Gtk.ScrolledWindow()
    area.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.ALWAYS)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=36)
    for i in range(80):
        body.append(
            Gtk.Label(label=f"Scrolltest   ·   {i + 1}", halign=Gtk.Align.START)
        )
    area.set_child(body)
    layer.set_child(area)
    layer.add_overlay(label)
    entry.set_halign(Gtk.Align.CENTER)
    entry.set_valign(Gtk.Align.CENTER)
    layer.add_overlay(entry)
    win.set_child(layer)
    results = []
    click = Gtk.GestureClick()
    click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    click.connect("pressed", lambda *_: results.append("click"))
    entry.add_controller(click)
    scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
    scroll.connect(
        "scroll", lambda _s, _x, y: results.append("scroll") if y > 0 else None
    )
    scroll.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    win.add_controller(scroll)

    def wait(t):
        end = time.monotonic() + t
        while time.monotonic() < end:
            c.check()
            time.sleep(0.015)

    paused = False
    try:
        c.open()
        print("GRANT", c.rect, c.dimensions, flush=True)
        for monitor in Gdk.Display.get_default().get_monitors():
            r = monitor.get_geometry()
            if [r.x, r.y, r.width, r.height] == c.rect:
                win.fullscreen_on_monitor(monitor)
                break
        else:
            raise RuntimeError("Kein passender Testmonitor")
        win.present()
        wait(1)
        ox, oy, w, h = c.rect
        point = [ox + w // 2, oy + h // 2]
        c.allowed(c.check(point=point))
        c.snapshot()
        wait(0.3)
        print("REVIEW", flush=True)
        for attempt in range(3):
            try:
                c.review(
                    "Testfeld anklicken, „DeskDive 42“ tippen, Pos1, scrollen", point
                )
                break
            except Interrupted as err:
                print("INTERRUPTED", str(err), flush=True)
                if c.guard.paused or "Übernahme" not in str(err) or attempt == 2:
                    raise
                label.set_text(
                    "Mausbewegung erkannt. Für einen neuen Versuch erneut mit Strg klicken."
                )

        print("APPROVED", flush=True)
        try:
            c.perform(dict(action="click"))
        except Interrupted:
            print(
                "Pointer offset",
                [round(a - b) for a, b in zip(c.check()["pointer"], point)],
                flush=True,
            )
            raise
        wait(0.15)
        assert "click" in results, results
        c.point = None
        c.perform(dict(action="type", text="DeskDive 42"))
        wait(0.25)
        typed = entry.get_text() == "DeskDive 42"
        c.perform(dict(action="key", key="Home"))
        wait(0.12)
        home = entry.get_position() == 0
        c.point = [ox + w // 4, oy + h // 2]
        c.perform(dict(action="scroll", steps=1))
        wait(0.45)
        print(
            "TEST",
            results,
            "typed",
            typed,
            "Home",
            home,
            "scroll",
            area.get_vadjustment().get_value(),
            flush=True,
        )
        assert typed and home and "scroll" in results
        label.set_text(
            "Eingaben erfolgreich. Jetzt Maus bewegen, dann zweimal schnell Esc drücken."
        )
        c.point = None
        c.hud("show", text="Übernahmetest   ·   Maus bewegen, dann zweimal Esc")
        end = c.arm + 5.9
        while time.monotonic() < end:
            try:
                c.safe()
            except Interrupted as exc:
                if "Übernahme" not in str(exc):
                    raise
                print("PAUSED", flush=True)
                break
            time.sleep(0.015)
        else:
            raise TimeoutError("Keine Übernahme erkannt")
        paused = True
        end = time.monotonic() + 23
        while time.monotonic() < end:
            c.check()
            time.sleep(0.015)
        raise TimeoutError("Kein Doppel-Escape erkannt")
    except RuntimeError as err:
        if not paused or "Doppel-Escape" not in str(err):
            raise
        print("DOUBLE ESCAPE STOP", flush=True)
    finally:
        win.destroy()
        c.close()


if __name__ == "__main__":
    main()

import sys

CLIENT = "Claude" if "--claude" in sys.argv else "T3 Code"


def approve(picture, guard=None):
    import base64

    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gdk, GLib, Gtk

    loop = GLib.MainLoop()
    window = Gtk.Window(title="DeskDive · " + CLIENT)
    window.set_default_size(900, 600)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    for side in ["top", "start", "end", "bottom"]:
        getattr(box, "set_margin_" + side)(16)
    window.set_child(box)
    box.append(Gtk.Label(label=f"Dieses Bild an {CLIENT} senden?", wrap=True))
    image = Gtk.Picture.new_for_paintable(
        Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(picture)))
    )
    image.set_content_fit(Gtk.ContentFit.CONTAIN)
    image.set_vexpand(True)
    box.append(image)
    row = Gtk.Box(spacing=10, halign=Gtk.Align.END)
    box.append(row)
    cancel = Gtk.Button(label="Abbrechen")
    send = Gtk.Button(label="Einmal senden")
    row.append(cancel)
    row.append(send)
    accepted = False

    def accept(*_):
        nonlocal accepted
        accepted = True
        loop.quit()

    send.connect("clicked", accept)
    cancel.connect("clicked", lambda *_: loop.quit())
    window.connect("close-request", lambda *_: loop.quit() or True)
    window.present()
    cancel.grab_focus()
    timer = GLib.timeout_source_new_seconds(45)
    timer.set_callback(lambda *_: loop.quit() or False)
    timer.attach()

    def check(*_):
        if guard:
            try:
                guard.check()
                if guard.guard.paused:
                    loop.quit()
            except Exception:
                loop.quit()
        return True

    watchdog = GLib.timeout_source_new(150)
    watchdog.set_callback(check)
    watchdog.attach()
    loop.run()
    watchdog.destroy()
    timer.destroy()
    window.destroy()
    return accepted

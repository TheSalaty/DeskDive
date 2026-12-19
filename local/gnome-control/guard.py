"""Read-only Linux takeover monitor. Never log text or retain ordinary keycodes."""

import fcntl
import os
import select
import struct
import threading
import time
from pathlib import Path

EVENT = struct.Struct("@llHHi")
CONTROL = (29, 97)
LEFT = 272
ESC = 1


def devices():
    result = {}
    for sysdev in Path("/sys/class/input").glob("event*"):
        dev = sysdev / "device"
        keys = sum(
            int(word, 16) << (64 * i)
            for i, word in enumerate(
                reversed((dev / "capabilities/key").read_text().split())
            )
        )
        rel = int((dev / "capabilities/rel").read_text(), 16)
        virtual = (
            "virtual" in sysdev.resolve().parts
            or int((dev / "id/bustype").read_text(), 16) == 6
        )
        keyboard = not virtual and all(keys & (1 << k) for k in (ESC, 29, 30))
        pointer = bool(keys & (1 << LEFT)) and rel & 3 == 3
        forwarded = (
            virtual
            and pointer
            and (dev / "name").read_text().startswith("Glide virtual pointer (")
        )
        if keyboard or (pointer and not virtual) or forwarded:
            result["/dev/input/" + sysdev.name] = (
                keyboard,
                pointer,
                virtual,
                str(sysdev.resolve()),
            )
    return result


class Guard:
    def __init__(self):
        self.fds = {}
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.worker = None
        self.failure = None
        self.last_esc = self.activity = self.last_check = 0
        self.paused = False
        self.ctrl = set()
        self.pressed = set()
        self.confirm = None
        self.devices = devices()
        if not any(d[0] for d in self.devices.values()) or not any(
            d[1] and not d[2] for d in self.devices.values()
        ):
            raise RuntimeError("Physische Tastatur oder Maus fehlt.")
        try:
            for path in self.devices:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                self.fds[path] = fd
                # EVIOCSCLOCKID keeps evdev and the shell on CLOCK_MONOTONIC.
                fcntl.ioctl(fd, 0x400445A0, struct.pack("i", time.CLOCK_MONOTONIC))
            self.worker = threading.Thread(target=self._watch, daemon=True)
            self.worker.start()
        except BaseException:
            self.close()
            raise

    def _watch(self):
        try:
            while not self.stopping.is_set():
                if select.select(list(self.fds.values()), [], [], 0.04)[0]:
                    with self.lock:
                        self._read()
        except Exception as exc:
            self.failure = exc

    def close(self):
        self.stopping.set()
        if self.worker:
            self.worker.join()
        for fd in self.fds.values():
            os.close(fd)
        self.fds.clear()

    def event(self, path, when, typ, code, value):
        keyboard, pointer, _, _ = self.devices[path]
        if typ == 0 and code == 3:
            raise RuntimeError("Eingabeüberwachung hat Ereignisse verloren.")
        if typ == 2 and pointer and value:
            self.activity = max(self.activity, when)
        if typ != 1 or value not in (0, 1):
            return
        if code < 256 and not keyboard:
            return
        self.activity = max(self.activity, when)
        if keyboard and code == ESC and value:
            if self.last_esc and 0 <= when - self.last_esc <= 0.350:
                raise RuntimeError("Doppel-Escape · Steuerung beendet.")
            self.paused = True
            self.last_esc = when
        if keyboard and code in CONTROL:
            if value:
                self.ctrl.add((path, code))
            else:
                self.ctrl.discard((path, code))
        if pointer and code == LEFT:
            if value and self.ctrl:
                self.pressed.add(path)
            else:
                if not value and path in self.pressed and self.ctrl:
                    self.confirm = (path, when)
                self.pressed.discard(path)

    def approved(self, approval, since):
        if not self.confirm or not approval:
            return False
        _path, when = self.confirm
        self.confirm = None
        return when > since and abs(approval["time"] / 1e6 - when) < 0.20

    def drain(self):
        if time.monotonic() - self.last_check >= 0.25:
            if self.devices != devices():
                raise RuntimeError("Eingabegeräte geändert. Bitte neu starten.")
            self.last_check = time.monotonic()
        if self.failure:
            raise self.failure
        with self.lock:
            self._read()

    def _read(self):
        # Read all sources in event order so Ctrl and a mouse on different
        # devices cannot be correlated in directory enumeration order.
        events = []
        for path, fd in self.fds.items():
            try:
                raw = os.read(fd, EVENT.size * 2048)
            except BlockingIOError:
                continue
            if not raw or len(raw) >= EVENT.size * 2048:
                raise RuntimeError("Eingabeüberwachung unterbrochen.")
            for sec, us, typ, code, value in EVENT.iter_unpack(raw):
                if typ in (0, 1, 2):
                    events.append((sec + us / 1e6, path, typ, code, value))
        for when, path, typ, code, value in sorted(events):
            self.event(path, when, typ, code, value)

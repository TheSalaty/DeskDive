"""Offline checks. No portal grants, device reads or live input."""

import time
import unittest
from unittest.mock import Mock, patch

from bridge import Bridge
from control import Control, Interrupted, Xdp, validate
from guard import Guard


class Tests(unittest.TestCase):
    def setUp(self):
        g = self.g = Guard.__new__(Guard)
        g.devices = {
            "kbd": (True, False, False, ""),
            "mouse": (False, True, False, ""),
            "glide": (False, True, True, ""),
        }
        g.ctrl, g.pressed = set(), set()
        g.confirm = None
        g.activity = g.last_esc = 0
        g.paused = False
        c = self.c = Control.__new__(Control)
        c.guard = g
        g.drain = Mock()
        c.index, c.focus, c.bounds = 1, 42, [1, 2, 3, 4]
        c.rect, c.preview = [2880, 0, 2880, 1620], (1440, 810)
        c.point, c.test_pid, c.held = None, None, []
        c.arm = c.last = time.monotonic()
        c.image = "ok"
        c.check = Mock(
            return_value=dict(
                modal=False, monitor=1, target=42, rect=c.bounds, visible=True, mods=0
            )
        )

    def test_ctrl_and_click(self):
        g = self.g
        g.event("glide", 1, 1, 29, 1)
        for t in (2, 4):
            g.event("mouse", t, 1, 272, 1)
            g.event("mouse", t + 0.1, 1, 272, 0)
            a = {"time": (t + 0.15) * 1e6}
            self.assertEqual(g.approved(a, 1), t == 4)
            self.assertFalse(g.approved(a, 1))
            g.event("kbd", 3, 1, 29, 1)

    def test_stale_confirmation(self):
        self.g.confirm = ("mouse", 1)
        self.assertFalse(self.g.approved({"time": 1e6}, 2))

    def test_escape(self):
        self.g.event("kbd", 1, 1, 1, 1)
        self.assertTrue(self.g.paused)
        with self.assertRaises(RuntimeError):
            self.g.event("kbd", 1.3, 1, 1, 1)

    def test_lost_events(self):
        with self.assertRaises(RuntimeError):
            self.g.event("mouse", 1, 0, 3, 0)

    def test_motion(self):
        self.c.safe()
        self.g.event("mouse", self.c.arm + 0.01, 2, 0, 2)
        with self.assertRaises(Interrupted):
            self.c.safe()

    def test_target_changes(self):
        for k, v in dict(
            modal=True, monitor=2, target=7, rect=[], visible=False, mods=4
        ).items():
            with (
                self.subTest(field=k),
                patch.dict(self.c.check.return_value, {k: v}),
                self.assertRaises(Interrupted),
            ):
                self.c.safe()

    def test_coordinates(self):
        self.assertEqual(self.c.target(dict(x=1439, y=809)), [5759, 1619])
        for x in (-1, 1440):
            with self.assertRaises(ValueError):
                self.c.target(dict(x=x, y=0))

    def test_parameters(self):
        for args in [
            dict(action="click", x=True, y=0),
            dict(action="key", key="Ctrl"),
            dict(action="scroll", x=1, y=2, steps=7),
            dict(action="type", text="x\ny"),
            dict(action="type", text="x" * 81),
        ]:
            with self.assertRaises(ValueError):
                validate(dict(image="ok", **args))

    def test_stale(self):
        for image, age in [("bad", 0), ("ok", 61)]:
            self.c.last = time.monotonic() - age
            with self.assertRaises(ValueError):
                self.c.act(dict(action="key", key="Tab", image=image))

    def test_release_on_error(self):
        fn = Mock(side_effect=[RuntimeError(), None])
        with self.assertRaises(RuntimeError):
            self.c.tap(fn, (272,), Xdp.ButtonState)
        fn.assert_called_with(272, Xdp.ButtonState.RELEASED)
        self.assertFalse(self.c.held)

    def test_unarmed(self):
        self.assertTrue(Bridge().call("desktop_act", {})["isError"])

    @patch("bridge.approve", return_value=False)
    def test_declined(self, _):
        b = Bridge()
        b.control = c = Mock()
        self.assertTrue(b.observe()["isError"])
        c.close.assert_called_once()
        self.assertIsNone(b.control)

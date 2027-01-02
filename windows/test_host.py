"""Host contract tests. No real user input or live screen is needed."""
import ctypes
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import host


class HostTests(unittest.TestCase):
    def test_frame(self):
        display = dict(width=1920, height=1080, x=-1920, y=200)
        point = dict(x=480, y=135, width=960, height=540)
        self.assertEqual(host.position(display, point), (-960, 470))
        for x in (-1, 960):
            with self.assertRaises(ValueError):
                host.position(display, dict(point, x=x))

    def test_launch_targets(self):
        apps = {"notepad": "notepad-id"}
        self.assertEqual(host.application("Notepad", apps), ("app", "notepad-id"))
        self.assertEqual(host.application("https://example.com", apps)[0], "url")
        self.assertEqual(host.application("mailto:a@example.com", apps)[0], "draft")
        for name in ("shell:AppsFolder", "file:///x", "cmd.exe /c echo test", "https:relative", "C:\\bad.exe"):
            with self.assertRaises(ValueError):
                host.application(name, apps)

    def test_lock(self):
        with patch.object(host, "locked", return_value=True):
            for op in ("query", "capture", "text", "input", "access", "open", "copy", "action"):
                with self.assertRaises(PermissionError):
                    host.handle(op)
            self.assertTrue(host.handle("locked"))
            host.handle("release")

    def test_held_modifier_survives_chord(self):
        with patch.object(host, "inject") as inject:
            host.key(29, True)
            host.press(30, 5)
            self.assertEqual(host.held, {29})
            host.release()
            self.assertFalse(host.held)
            self.assertEqual(inject.call_args.args, (29, 10))
        self.assertEqual(ctypes.sizeof(host.Keyboard), 40)

    def test_unicode(self):
        with patch.object(host, "gui", create=True) as gui, patch.object(host, "locked", return_value=False), \
                patch.object(host, "inject") as inject:
            gui.GetForegroundWindow.return_value = 1
            host.write("a😀")
            self.assertEqual([call.args for call in inject.call_args_list],
                             [(97, 4), (97, 6), (55357, 4), (55357, 6), (56832, 4), (56832, 6)])
            with self.assertRaises(PermissionError):
                host.handle("text", text="wrong window", address="0x2")

    def test_clipboard_text(self):
        with patch.object(host, "clip", create=True) as clip:
            host.clipboard("copy", data="SGVsbG8=", mime="text/plain")
            clip.SetClipboardData.assert_called_once_with(13, "Hello")
            clip.CloseClipboard.assert_called_once()

    @unittest.skipUnless(sys.platform == "win32", "Windows interpreter required")
    def test_native_worker(self):
        result = subprocess.run([sys.executable, "-I", "-u", str(Path(host.__file__))],
                                input='{"op":"locked"}\n{"op":"release"}\n',
                                capture_output=True, text=True, check=True, timeout=30)
        locked, released = map(json.loads, result.stdout.splitlines())
        self.assertIsInstance(locked["result"], bool)
        self.assertIsNone(released["result"])


if __name__ == "__main__":
    unittest.main()

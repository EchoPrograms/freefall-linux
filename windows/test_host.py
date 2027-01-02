"""Host contract tests. No real user input or live screen is needed."""
import ctypes
import json
import subprocess
import sys
import tempfile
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
        apps = {"visual studio code": "code-id", "notepad++": "npp-id", "notepad": "notepad-id"}
        self.assertEqual(host.application("Visual-Studio Code", apps), ("app", "code-id"))
        self.assertEqual(host.suggestions("studio", apps), {"open": None, "fit": True, "apps": ["visual studio code"]})
        self.assertEqual(host.suggestions("gimp", apps), {"open": None, "fit": False, "apps": sorted(apps)})
        with self.assertRaises(ValueError):
            host.application("notepad", {"note-pad": "a", "note pad": "b"})  # Never guess between two.
        with tempfile.TemporaryDirectory() as home, patch.object(host.Path, "home", return_value=Path(home)):
            (Path(home) / "My Projects").mkdir()
            self.assertEqual(host.application("my projects", apps), ("folder", str(Path(home) / "My Projects")))
            self.assertEqual(host.application("home", apps), ("folder", home))
            with self.assertRaises(ValueError):
                host.application("../My Projects", apps)

    def test_open_replies(self):
        with patch.object(host, "locked", return_value=False), patch.object(host.os, "startfile", create=True) as start, \
                patch.object(host, "apps", {"chrome": r"C:\Programs\chrome.exe"}, create=True):
            self.assertEqual(host.handle("check", name="Chrome"), ["chrome"])
            self.assertFalse(host.handle("check", name="missing app"))
            self.assertIsNone(host.handle("open", name="missing app")["open"])
            with self.assertRaises(ValueError):
                host.handle("folder", path=__file__)
            start.assert_not_called()
            host.handle("folder", path=str(Path(__file__).parent))
            start.assert_called_once()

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
            inject.reset_mock()
            host.write("\r\n\t")
            self.assertEqual([call.args for call in inject.call_args_list], [(28, 8), (28, 10), (15, 8), (15, 10)])
            gui.GetForegroundWindow.side_effect = [1, 1, 2]  # Return opened another window.
            inject.reset_mock()
            with self.assertRaises(PermissionError):
                host.write("\nx")
            self.assertEqual(inject.call_count, 2)

    def test_launcher_chords(self):
        self.assertEqual(host.shortcut("CTRL+ALT+T"), dict(key="t", modmask=12, dispatcher="exec"))
        for invalid in ("", "None", "F", "ctrl+esc", "alt+q+w", "CTRL+INVALID+G"):
            self.assertIsNone(host.shortcut(invalid))
        with patch.object(host, "known_folder", return_value="redirected") as lookup:
            self.assertEqual(host.application("Documents", {}), ("folder", "redirected"))
            lookup.assert_called_once_with("documents")

    def test_t3_links(self):
        with patch.object(host, "locked", return_value=False), patch.object(host.os, "startfile", create=True) as start:
            link = "t3code://threads/abc-123/def-456"
            host.handle("t3", url=link)
            start.assert_called_once_with(link)
            for url in ("file:///x", link + "/more", link + "?other=1"):
                with self.assertRaises(ValueError):
                    host.handle("t3", url=url)
            start.assert_called_once_with(link)

    def test_clipboard_text(self):
        with patch.object(host, "clip", create=True) as clip:
            host.clipboard("copy", data="SGVsbG8=", mime="text/plain")
            clip.SetClipboardData.assert_called_once_with(13, "Hello")
            clip.CloseClipboard.assert_called_once()

    @unittest.skipUnless(sys.platform == "win32", "Windows interpreter required")
    def test_native_window(self):
        import win32api
        import win32gui
        import win32process
        with patch.multiple(host, create=True, api=win32api, gui=win32gui, process=win32process,
                            kernel=ctypes.windll.kernel32):
            hwnd = win32gui.CreateWindowEx(0, "Edit", "Freefall fixture", 0, 10, 20, 200, 80, 0, 0, 0, None)
            try:
                result = host.window(hwnd)
                self.assertEqual(result["title"], "Freefall fixture")
                self.assertEqual(result["pid"], win32api.GetCurrentProcessId())
                self.assertEqual(result["address"], hex(hwnd))
                self.assertEqual(result["workspace"], {"id": 1})
            finally:
                win32gui.DestroyWindow(hwnd)

    @unittest.skipUnless(sys.platform == "win32", "Windows interpreter required")
    def test_native_focus(self):
        import win32api
        import win32gui
        with patch.multiple(host, create=True, api=win32api, gui=win32gui):
            windows = [win32gui.CreateWindowEx(0, "Edit", f"Freefall {n}", 0x10CF0000, 10, 20, 200, 80, 0, 0, 0, None)
                       for n in range(2)]
            try:
                win32gui.ShowWindow(windows[0], 6)
                self.assertTrue(win32gui.IsIconic(windows[0]))
                for hwnd in windows:
                    host.action("focus", hex(hwnd))
                    self.assertEqual(win32gui.GetForegroundWindow(), hwnd)
                    self.assertFalse(win32gui.IsIconic(hwnd))
            finally:
                for hwnd in windows:
                    win32gui.DestroyWindow(hwnd)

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

"""WSL routes through the private bridge. No Windows machine needed."""
import asyncio
import base64
import os
import sys
from pathlib import Path
from unittest.mock import patch, AsyncMock, Mock
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compositor
import lockscreen
import winbridge
import winpaths
import winaudio


async def check():
    assert compositor.kind() == "windows"
    assert compositor.platform() == "windows"
    assert compositor.command("workspace", "e+1")[-2:] == ["workspace", "e+1"]
    assert compositor.clear_lock() is None
    assert compositor.lockers() == [compositor.command("lock")]
    with patch("winbridge.request", side_effect=OSError("disconnected")):
        assert lockscreen.locked()
    with patch("winbridge.request", return_value=False):
        assert not lockscreen.locked()
    with patch("winbridge.request", return_value=base64.b64encode(b"image").decode()) as call:
        assert winbridge.tool("grim", ["-o", "panel", "-t", "jpeg", "-q", "50", "-"]) == b"image"
        call.assert_called_once_with("capture", output="panel", fmt="jpeg", quality=50, scale=1)
    assert not winpaths.native_t3()
    import t3
    with patch.dict(os.environ, FREEFALL_T3_WINDOWS_HOME="/mnt/c/Users/A B", FREEFALL_T3_WINDOWS_CLI="/mnt/c/t3.exe"):
        assert winpaths.projects() == Path("/mnt/c/Users/A B/Freefall")
        with patch("winpaths.convert", return_value=r"C:\Users\A B\Freefall") as convert:
            assert winpaths.same_workspace("c:/users/a b/Freefall", winpaths.projects())
            convert.assert_called_once_with("-w", winpaths.projects())
        with patch("winpaths.convert", return_value="/mnt/c/Users/A B") as convert:
            assert winpaths.to_linux(r"C:\Users\A B") == "/mnt/c/Users/A B"
            assert winpaths.to_linux("/tmp/test") == "/tmp/test"
            convert.assert_called_once()
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "Freefall"
            runtime = Path(tmp) / "runtime.json"
            with patch.object(t3, "RUNTIME", runtime), patch.object(t3, "PROJECT_DIR", root):
                runtime.write_text('{"origin":"http://127.0.0.1:1234","pid":0}')
                with patch("os.kill", side_effect=AssertionError("Windows PID used in WSL")):
                    assert t3._runtime()["pid"] == 0
                runtime.write_text('{"origin":"http://example.com:1234","pid":0}')
                try:
                    t3._runtime()
                except ValueError:
                    pass
                else:
                    raise AssertionError("Nonlocal native T3 origin accepted")
                driver = t3.T3()
                driver._projects = AsyncMock(return_value=[])
                driver._http = AsyncMock(return_value={"id": "new"})
                try:
                    with patch("winpaths.convert", return_value=r"C:\Users\Example\Freefall"):
                        assert await driver._project(root / "agent") == "new"
                        assert driver._http.call_args.args[-1]["workspaceRoot"] == r"C:\Users\Example\Freefall"
                        driver._projects.return_value = [{"workspaceRoot":"c:/users/example/freefall", "id":"existing"}]
                        assert await driver._project(root / "agent") == "existing"
                        driver._http.assert_awaited_once()
                finally:
                    await driver.close()
    with patch("winaudio.shutil.which", return_value=None):
        assert winaudio.start(None) is None
    assert winaudio.route(None, "ffguide_in") == []
    echo = Mock(audio_socket="/tmp/private", filtered=False)
    echo.poll.return_value = None
    with patch("pathlib.Path.is_socket", return_value=True), patch("winaudio.subprocess.run") as load:
        load.return_value.returncode = 0
        winaudio.wait(echo)
        assert "--server=unix:/tmp/private" in load.call_args.args[0]
        assert winaudio.route(echo, "ffguide_in")[-1] == "--device=ffguide_in"
        echo.poll.return_value = 1
        assert not winaudio.route(echo, "ffguide_in")
    import desktop
    import native
    assert native.PLATFORM == "windows"
    assert "Windows computer" in native.prompt._PROMPTS["windows"]
    desk = desktop.Desktop("panel")
    display = dict(name="panel", width=1280, height=720, x=-1280, y=0, scale=1, transform=0, focused=True)
    def query(op, which):
        assert op == "query"
        return {"monitors": [display], "activewindow": {"class": "editor", "address": "0x22"},
                "cursorpos": {"x": -640, "y": 360}}[which]
    with patch("winbridge.request", side_effect=query):
        assert (await desk.state())["frontmost_app"] == "editor"
        assert (await desk.cursor(640, 360))["x"] == 320
        display["x"] = 0
        try:
            await desk.state()
        except RuntimeError as error:
            assert "geometry" in str(error)
        else:
            raise AssertionError("changed display accepted")
    with patch("winbridge.request") as call:
        await desk.write("text")
        call.assert_called_once_with("text", text="text", address="0x22")
    display["x"] = -1280
    clients = [{"class": "chrome", "title": "Page", "address": "0x33", "pid": 1, "mapped": True, "monitor": 0}]
    display["id"] = 0
    opened = []
    def host(op, **fields):
        if op == "query":
            return {"monitors": [display], "activewindow": clients[0], "clients": clients}[fields["which"]]
        if op == "check":
            return ["chrome"] if fields["name"] == "google chrome" else False
        opened.append(fields["name"])
        return {"open": None, "fit": False, "apps": ["Notepad"]} if fields["name"] == "gimp" else {"open": "app"}
    with patch("winbridge.request", side_effect=host), patch("desktop.call", AsyncMock()) as focus, patch("desktop.asyncio.sleep", AsyncMock()):
        desk.geometry = None
        await desk.state()
        assert (await desk.open("google chrome"))["opened_app"] == "chrome"
        assert focus.call_args.args[-2:] == ("focus", "0x33") and not opened  # The window that was open, not a new one.
        try:
            await desk.open("google chrome", typing=True)
        except RuntimeError as error:
            assert str(error) == "stale_target" and opened == ["google chrome"]
        else:
            raise AssertionError("typing into an old window")
        try:
            await desk.open("gimp")
        except ValueError as error:
            assert str(error) == "open_not_found" and desk.apps["apps"] == ["Notepad"]
        else:
            raise AssertionError("opened a missing app")
    with patch("winbridge.request") as call, TemporaryDirectory() as tmp:
        winbridge.tool("notify-send", ["-u", "critical", "Pairing", "Code: 1"])
        call.assert_called_with("notify", title="Pairing", text="Code: 1")
        with patch("winpaths.convert", return_value=r"\\wsl.localhost\Ubuntu\tmp") as convert:
            winbridge.tool("xdg-open", [tmp])
            convert.assert_called_once_with("-w", Path(tmp).resolve())
            call.assert_called_with("folder", path=r"\\wsl.localhost\Ubuntu\tmp")
        winbridge.tool("xdg-open", ["https://example.com"])
        call.assert_called_with("open", name="https://example.com")


if __name__ == "__main__":
    with patch.dict(os.environ, FREEFALL_WINDOWS="1"):
        asyncio.run(check())
    print("windows ok")

"""WSL routes through the private bridge. No Windows machine needed."""
import asyncio
import base64
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compositor
import lockscreen
import winbridge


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


if __name__ == "__main__":
    with patch.dict(os.environ, FREEFALL_WINDOWS="1"):
        asyncio.run(check())
    print("windows ok")

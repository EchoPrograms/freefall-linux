"""Whether everything typed in small pieces arrives, as live dictation does it. No model.

    LAB_OUT=<dir> ./enter.sh python3 ~/.local/opt/freefall/lab/type_probe.py firefox|chromium|electron43 [wtype options]
"""

import json
import os
import subprocess as sp
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = b"""<!doctype html><meta charset=utf8><title>Typing</title><body style="background:#222;color:#eee"><div id=a contenteditable style="height:500px;font:18px sans-serif" autofocus></div>
<script>let n=0,K=[];a.focus();addEventListener('keydown',e=>{if(e.key.length>1&&!['Shift','Backspace','Enter'].includes(e.key))K.push(e.key+'/'+e.code)});const s=()=>fetch('/',{method:'POST',body:JSON.stringify([++n,a.innerText,K])});new MutationObserver(s).observe(a,{subtree:true,childList:true,characterData:true})</script>"""
seen = [[0, "", []]]


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(PAGE)

    def do_POST(self):
        got = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen[0] = max(seen[0], got)  # Requests may overtake each other.
        self.send_response(204); self.end_headers()

    def log_message(self, *a): pass


port = int(os.environ["LAB_PORT"])
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever, daemon=True).start()
app, url = sys.argv[1], f"http://127.0.0.1:{port}/"
if app == "electron43":
    d = Path("/tmp/e"); d.mkdir()
    (d / "package.json").write_text('{"name":"t","main":"m.js"}')
    (d / "m.js").write_text("const {app,BrowserWindow}=require('electron');app.whenReady().then(()=>new BrowserWindow().loadURL('%s'))" % url)
    cmd = ["electron43", "--no-sandbox", "--ozone-platform=wayland", str(d)]
else:
    cmd = [app, url] if app == "firefox" else [app, "--no-sandbox", "--no-first-run", "--ozone-platform=wayland", "--user-data-dir=/tmp/c", url]
sp.Popen(cmd, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
time.sleep(6)
CODE = r"""
import asyncio, json, os, sys, time
sys.path.insert(0, sys.argv[1]); 
import desktop
words = (
    "What explains this is that there is something wrong with the way Codex uses its usage or displays it. Fix your mess, please. "
    "\u201cQuoted\u201d don't 100% #tag /usr/bin (a) [b] {c} <d> x=1; É ñ ü & * ~ ^ | @home $5 + - _ ` ' \" \\ ? ! : 0 9 Z"
).split(" ")
LONG = "\nThe quick brown fox jumps over 13 lazy dogs; VEXED Zyklon-Q. (JKWP) [HMGB] {FLCU} 24567890 <a@b.c> #1 $2 %3 ^4 &5 *6 +7 =8 ~9 `x` 'y' \"z\" \\ | / ? ! : _ end  two spaces"
async def main():
    mon = (await desktop.query("monitors"))[0]["name"]
    d = desktop.Desktop(mon) if desktop.Desktop.__init__.__code__.co_argcount == 2 else desktop.Desktop()
    d.output = mon
    await d.state()
    text = ""
    t = time.monotonic()
    for i, w in enumerate(words):
        new = (text + " " + w).strip()
        await d.rewrite(d.focus.get("address"), text, new); text = new
        await asyncio.sleep(0.12)
    mid = time.monotonic() - t
    new = text.replace("usage or displays it", "limits, or how it shows them")
    await d.rewrite(d.focus.get("address"), text, new)
    t = time.monotonic()
    await d.rewrite(d.focus.get("address"), new, new + LONG); new += LONG
    long = round((time.monotonic() - t) * 1000)
    print(json.dumps([new, round(mid / len(words) * 1000 - 120), long]))
    await d.close() if hasattr(d, "close") else None
asyncio.run(main())
"""
r = sp.run([ROOT / "squashfs-root/python/bin/python3", "-I", "-c", CODE, str(ROOT / "gui")], capture_output=True, text=True, timeout=60)
last = None
while last != seen[0]:  # The page is slower than the keyboard under load.
    last = seen[0]
    time.sleep(1)
sp.run(["grim", Path.home() / "out/typing.png"])
if r.returncode:
    sys.exit(r.stderr[-900:])
want, ms, long = json.loads(r.stdout.splitlines()[-1])
got = seen[0][1].replace("\u00a0", " ").strip()
print(app, "ok" if got == want else "WRONG", f"{ms} ms a piece, long text {long} ms", "other keys:", set(seen[0][2]))
if got != want:
    print(" want", want, "\n got ", got)
    sys.exit(1)

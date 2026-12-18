"""The whole packaged app on a real desktop: talk key, panel, a planner served
by a local stand-in model, the confirmation, and our own fixture window.
No network. Opt-in like test_desktop.py, after `npm run dist`:

    $env:WINDIVE_DESKTOP_TEST = "1"; .venv\\Scripts\\python.exe -m pytest tests/test_app.py
"""

import asyncio
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_desktop import wait_until_idle

ROOT = Path(__file__).resolve().parent.parent
APP = Path(os.environ.get("WINDIVE_APP") or ROOT / "build" / "app" / "win-unpacked" / "WinDive.exe")
pytestmark = pytest.mark.skipif(
    os.environ.get("WINDIVE_DESKTOP_TEST") != "1" or not APP.exists(), reason="drives the real desktop"
)
PORT = 9333


class Model(BaseHTTPRequestHandler):
    """An OpenAI-compatible model that knows one task."""

    turns = 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        text = json.dumps(body["messages"], ensure_ascii=False)
        ids = {m[2]: m[1] for m in re.finditer(r'#(\d+) \w+ \\"([^"\\]+)\\"', text)}
        Model.turns += 1
        if Model.turns == 1 and "Title" in ids:
            reply = f'type #{ids["Title"]} "from the model"\npress #{ids["Send message"]}\n'
        else:
            reply = 'done "Wrote the title and sent it"\n'
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for part in (reply[i : i + 9] for i in range(0, len(reply), 9)):
            chunk = {"choices": [{"index": 0, "delta": {"content": part}}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


def page(view: str, code: str):
    """Run `code` in one of the app's pages, over its debugging port."""
    import httpx
    import websockets

    async def go():
        tabs = httpx.get(f"http://127.0.0.1:{PORT}/json", timeout=3).json()
        url = next(t["webSocketDebuggerUrl"] for t in tabs if f"view={view}" in t["url"])
        async with websockets.connect(url, max_size=None) as ws:
            ask = {"id": 1, "method": "Runtime.evaluate", "params": {"expression": code, "returnByValue": True}}
            await ws.send(json.dumps(ask))
            while (answer := json.loads(await ws.recv())).get("id") != 1:
                pass
            return answer["result"]["result"].get("value")

    return asyncio.run(go())


def until(check, timeout=15, what="it never happened"):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if value := check():
                return value
        except Exception:
            pass
        time.sleep(0.1)
    pytest.fail(what)


class User:
    """Input without the engine's tag, as a person's would be."""

    def __init__(self):
        self.u = ctypes.windll.user32

    def key(self, *vks, hold=0.06):
        for vk in vks:
            self.u.keybd_event(vk, 0, 0, 0)
        time.sleep(hold)
        for vk in reversed(vks):
            self.u.keybd_event(vk, 0, 2, 0)

    def write(self, text):
        for ch in text:
            self.key(0x20 if ch == " " else ord(ch.upper()), hold=0.01)

    def click(self, x, y):
        self.u.SetCursorPos(int(x), int(y))
        time.sleep(0.1)
        self.u.mouse_event(2, 0, 0, 0, 0)
        self.u.mouse_event(4, 0, 0, 0, 0)


def test_the_whole_app(tmp_path):
    from windive import win

    win.ensure_dpi_aware()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = tmp_path / "home"
    home.mkdir()
    chosen = {
        "provider": "openai-compatible:stand-in", "second_check": False, "stt": "whisper:small", "mode": "drive",
        "consent": ["openai-compatible"], "hotkey": "Ctrl+Space",
    }  # fmt: skip
    (home / "settings.json").write_text(json.dumps(chosen))
    out = tmp_path / "state.json"
    env = os.environ | {
        "WINDIVE_HOME": str(home),
        "FREEFALL_OPENAI_COMPATIBLE_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
    }
    fixture = subprocess.Popen([sys.executable, str(Path(__file__).with_name("fixture_app.py")), str(out)])
    wait_until_idle(win)
    app = subprocess.Popen([str(APP), f"--remote-debugging-port={PORT}", f"--user-data-dir={tmp_path / 'profile'}"], env=env)
    user = User()
    try:
        visible = lambda view: page(view, "!!document.querySelector('[data-glass]')")  # noqa: E731
        until(lambda: visible("panel"), 30, "the panel did not open on start")
        time.sleep(1.2)
        backdrop = page("panel", "document.querySelector('canvas').width")
        assert backdrop > 700

        # Our windows are on screen but not in screenshots.
        pids = {app.pid}
        hwnds = []

        def each(h, _):
            if win.pid_of(h) in pids and win.user32.IsWindowVisible(h):
                hwnds.append(h)
            return True

        win.user32.EnumWindows(win.ENUMPROC(each), 0)
        affinity = []
        for h in hwnds:
            value = ctypes.c_uint32()
            win.user32.GetWindowDisplayAffinity(h, ctypes.byref(value))
            if win.title(h) == "WinDive":
                affinity.append(value.value)
        assert affinity and set(affinity) == {0x11}, affinity

        # The talk key closes it and opens it again.
        user.key(0x11, 0x20)
        until(lambda: not visible("panel"), 5, "a tap of the talk key did not hide the panel")
        time.sleep(0.4)
        target = next(h for h in win.top_windows() if win.title(h) == "WinDive Fixture")
        assert win.activate(target)
        time.sleep(0.6)
        user.key(0x11, 0x20)
        until(lambda: visible("panel"), 5, "a tap of the talk key did not open the panel")
        until(lambda: win.pid_of(win.foreground()) == app.pid, 5, "the panel never got the keyboard")
        until(lambda: page("panel", "document.activeElement.tagName === 'INPUT'"), 5, "the request field is not focused")
        user.write("send the title")
        assert page("panel", "document.querySelector('input').value") == "send the title"
        user.key(0x0D)

        # It asks before it sends. Answer with a real click.
        until(lambda: page("island", "!!document.querySelector('[role=alertdialog]')"), 25, "it never asked")
        state = json.loads(out.read_text())
        assert state["name"] == "from the model" and state["sent"] == 0
        time.sleep(0.7)
        spot = page(
            "island",
            "(() => { const b = [...document.querySelectorAll('button')].find(b => b.textContent === 'Allow once')"
            ".getBoundingClientRect(); const k = devicePixelRatio;"
            " return [(screenX + b.x + b.width / 2) * k, (screenY + b.y + b.height / 2) * k] })()",
        )
        user.click(*spot)
        until(lambda: not page("island", "!!document.querySelector('[role=alertdialog]')"), 5, "the click missed")
        until(lambda: json.loads(out.read_text())["sent"] == 1, 10, "the allowed press never reached the app")
        assert win.foreground() == target, "answering took the focus away from the app"
        until(lambda: "Wrote the title" in page("island", "document.body.innerText"), 20, "it never finished")
        assert json.loads(out.read_text())["sent"] == 1
    finally:
        fixture.terminate()
        subprocess.run(["taskkill", "/PID", str(app.pid), "/T", "/F"], capture_output=True)
        server.shutdown()

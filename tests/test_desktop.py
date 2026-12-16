"""End to end on a real Windows desktop: real capture, UI Automation and
SendInput against our own fixture window, with a scripted planner and no
network. Takes the mouse and keyboard for a few seconds, so it is opt-in:

    $env:WINDIVE_DESKTOP_TEST = "1"; .venv\\Scripts\\python.exe -m pytest tests/test_desktop.py
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("WINDIVE_DESKTOP_TEST") != "1", reason="drives the real desktop")


IDLE_S = 8


def wait_until_idle(win):
    """These tests type for real: start only once nobody is using the PC."""
    end = time.monotonic() + 600
    while win.idle_seconds() < IDLE_S:
        if time.monotonic() > end:
            pytest.skip("the PC was in use for ten minutes")
        time.sleep(0.5)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    from windive import engine as eng
    from windive import settings, win

    monkeypatch.setattr(settings, "HOME", tmp_path / "home")
    prompts = []

    class Planner(eng.FakeProvider):
        """Replaces {Name} in the script with the element's number this turn."""

        async def stream(self, messages, **kw):
            context = messages[-1].content
            prompts.append(context)
            ids = {m[2]: m[1] for m in re.finditer(r'#(\d+) \w+ "([^"]+)"', context)}
            self.scripts = [re.sub(r"\{([^}]+)\}", lambda m: "#" + ids.get(m[1], "9999"), s) for s in self._raw]
            async for x in super().stream(messages, **kw):
                yield x

        def __init__(self, model, script):
            super().__init__(model, script)
            self._raw = list(self.scripts)

    monkeypatch.setattr(eng, "FakeProvider", Planner)
    out = tmp_path / "state.json"
    proc = subprocess.Popen([sys.executable, str(Path(__file__).with_name("fixture_app.py")), str(out)])
    hwnd = None
    end = time.monotonic() + 15
    while time.monotonic() < end and not hwnd:
        time.sleep(0.2)
        hwnd = next((h for h in win.top_windows() if win.title(h) == "WinDive Fixture"), None)
    assert hwnd, "the fixture window never appeared"
    s = settings.Settings(provider="fake:test", mode="drive")
    events = []
    reply = {}

    def emit(event, *values):
        events.append((event, *values))
        if event == "confirm":
            e.reply(reply["yes"])

    e = eng.Engine(s, emit)

    def run(*script, text="test task", answer=None, timeout=40, lose=False):
        wait_until_idle(win)
        assert win.activate(hwnd), "the fixture window could not be brought to the front"
        events.clear()
        reply["yes"] = bool(answer)
        e.script = list(script)
        real, lost = eng.Feed.lookup, []

        def lookup(feed, table, n):
            if lose and not lost:
                lost.append(n)
                return None
            return real(feed, table, n)

        monkeypatch.setattr(eng.Feed, "lookup", lookup)
        e.submit(text)
        stop = time.monotonic() + timeout
        while not any(x[0] == "finished" for x in events) and time.monotonic() < stop:
            time.sleep(0.02)
        done = [x[1:] for x in events if x[0] == "finished"]
        steps = [x[1:] for x in events if x[0] == "step"]
        assert done, f"no result; steps: {steps}"
        time.sleep(0.2)
        asked = [x[1:] for x in events if x[0] == "confirm"]
        return done[0], steps, asked, json.loads(out.read_text(encoding="utf-8"))

    yield type(
        "Rig",
        (),
        {
            "run": staticmethod(run),
            "hwnd": hwnd,
            "prompts": prompts,
            "engine": e,
            "settings": s,
            "events": events,
            "reply": reply,
            "state": staticmethod(lambda: json.loads(out.read_text(encoding="utf-8"))),
        },
    )
    e.close()
    proc.terminate()


def test_types_and_presses_by_element(rig):
    text = "0, 1, 1, 2, 3, 5, 8, 13, 21, 34, 55 héllo 你好"
    done, steps, _, state = rig.run(f'type {{Title}} "{text}"\npress {{Count up}}\ndone "ok"\n', 'done "ok"\n')
    assert state["name"] == text, (done, steps)
    assert state["count"] == 1, (done, steps)
    assert done[0] == "done"


def test_password_is_never_read_or_typed(rig):
    done, steps, _, state = rig.run('type {Password} "x"\ndone "ok"\n', answer=True)
    assert state["password"] == "hunter2-secret"
    assert rig.prompts and all("hunter2" not in p for p in rig.prompts)


def test_send_asks_first(rig):
    done, _, asked, state = rig.run('press {Send message}\ndone "ok"\n', 'done "ok"\n', answer=False)
    assert asked and state["sent"] == 0, done
    done, _, asked, state = rig.run('press {Send message}\ndone "ok"\n', 'done "ok"\n', answer=True)
    assert asked and state["sent"] == 1, done


def test_shortcuts_work_and_delete_asks(rig):
    script = 'type {Title} "abc"\npress ctrl+a\npress delete\ntype "done"\ndone "ok"\n'
    done, steps, asked, state = rig.run(script, 'done "ok"\n', answer=True)
    assert state["name"] == "done", (done, steps)
    assert asked[0][0] == "Press Delete"


def test_dry_run_touches_nothing(rig):
    rig.settings.mode = "dry-run"
    done, _, _, state = rig.run('type {Title} "no"\npress {Count up}\nclick 640 360\ndone "ok"\n')
    assert state["name"] == "" and state["count"] == 0, done


def test_live_hears_acts_and_asks(rig):
    """The whole Live path with a scripted model: sound in, tools out, our gate between."""
    import asyncio

    import numpy as np

    from freefall.live.fake import FakeLiveBackend
    from windive import win
    from windive.live import Live

    wait_until_idle(win)
    assert win.activate(rig.hwnd)
    e = rig.engine
    model = FakeLiveBackend(
        script=[
            [("act", {"lines": ['click @"title field"', 'type "by voice"', 'click @"count up button"']})],
            [("act", {"lines": ['click @"send message button"']})],
        ]
    )
    live = Live(e, "fake:test", backend=model, microphone=False)
    asyncio.run_coroutine_threadsafe(e._open_live(live), e.loop).result(30)
    assert e._live is live
    t = np.arange(2400) / 24000
    voice = (np.sin(2 * np.pi * 200 * t) * 9000).astype(np.int16).tobytes()

    def say_something():
        for pcm in [voice] * 5 + [b"\0" * 4800] * 6:
            e._call(live.hear, pcm)
            time.sleep(0.1)

    say_something()
    end = time.monotonic() + 25
    while not model.results and time.monotonic() < end:
        time.sleep(0.1)
    assert model.results and model.results[0][1]["ok"], model.results
    assert rig.state()["name"] == "by voice" and rig.state()["count"] == 1, model.results
    rig.reply["yes"] = False
    say_something()
    while len(model.results) < 2 and time.monotonic() < end + 25:
        time.sleep(0.1)
    assert "denied" in model.results[1][1]["error"] and rig.state()["sent"] == 0, model.results
    e.live(False)
    while e._live is not None or e._live_turning:
        time.sleep(0.05)
    assert any(x[0] == "live" and x[1] is False for x in rig.events)


def test_a_step_that_misses_does_not_end_the_task(rig):
    """The first turn aims at a control that is gone; the second finishes the job."""
    done, steps, _, state = rig.run(
        'type {Title} "first"\npress {Count up}\ndone "too early"\n',
        'type {Title} "second"\npress {Count up}\ndone "ok"\n',
        lose=True,
    )
    assert done == ("done", "ok") and state["name"] == "second" and state["count"] == 1, (done, steps)

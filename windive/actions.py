"""Run the planner's lines on Windows: paced input, UI Automation elements, `open`, drawings."""

from __future__ import annotations

import asyncio
import io
import time
from typing import Callable

from freefall.act.events import OSEvent
from freefall.act.executor import INPUT_VERBS, Executor, ExecResult
from freefall.act.windows import WindowsBackend
from freefall.commands import ELEMENT_REF_VERBS, ELEMENT_VERBS, MUTATING, Command
from freefall.draw import ALL_DRAW_VERBS
from freefall.safety.gate import AX_FOCUS_FAILED

from . import win
from .apps import OpenError

# Windows 11's Notepad drops and repeats characters sent in one burst
# (walidboulanouar/freefall#939); one character at a time arrives intact.
CHAR_PAUSE_S = 0.012
MODIFIER_WAIT_S = 2.0


class PacedBackend(WindowsBackend):
    """SendInput, one character at a time, and never into the wrong window."""

    name = "sendinput-paced"

    def __init__(self, stopped: Callable[[], bool], holding: Callable[[], bool]) -> None:
        super().__init__()
        self.stopped, self.holding = stopped, holding
        self.front = 0  # the window a `type` line started in

    def _wait_modifiers(self) -> None:
        """The talk key may still be down: Ctrl plus our typing would be shortcuts."""
        end = time.monotonic() + MODIFIER_WAIT_S
        while not self.holding() and (down := win.held_modifiers()):
            if self.stopped():
                return
            if time.monotonic() > end:
                raise OSError(f"you are holding {' and '.join(down)}; let go and ask again")
            time.sleep(0.02)

    def post(self, e: OSEvent) -> None:
        if e.kind in {"unicode", "key_down", "mouse_down"}:
            self._wait_modifiers()
        if e.kind != "unicode":
            super().post(e)
            return
        for ch in (e.text or "").replace("\r\n", "\n"):
            if self.stopped():
                return
            if self.front and win.foreground() != self.front:
                raise OSError("another window came to the front while typing, so typing stopped")
            super().post(OSEvent("unicode", text=ch, flags=e.flags))
            time.sleep(CHAR_PAUSE_S)


class WinExecutor(Executor):
    """The engine's executor plus the lines it leaves to a desktop client."""

    def __init__(self, backend, clock, killswitch, live, *, feed, automation, apps, show) -> None:
        super().__init__(backend, clock, killswitch, live)
        self.feed, self.uia, self.apps, self.show = feed, automation, apps, show

    async def execute(self, cmd, frame) -> ExecResult:
        res = ExecResult(cmd)
        if frame is not None:
            self._announce(cmd, frame)
        if cmd.verb in ALL_DRAW_VERBS or cmd.verb in ("point_at", "el_point"):
            res.posted_t = self.clock.now()
            return res
        if cmd.verb not in MUTATING and cmd.verb not in INPUT_VERBS and cmd.verb not in ELEMENT_VERBS:
            return await super().execute(cmd, frame)
        if self.live and cmd.verb in MUTATING:
            front = win.foreground()
            if cmd.verb not in ("open", "copy") and win.is_elevated(front) and not win.self_elevated():
                res.error = "the window in front runs as administrator, and Windows blocks input to it"
                return res
            if win.is_own(front) and cmd.verb in ("type", "press", "hold"):
                # Keys follow focus: give it back to the app the user was in.
                if not (self.feed.target and win.activate(self.feed.target)):
                    res.error = "no app window is in front; open one or click in it first"
                    return res
        if cmd.verb in ELEMENT_VERBS:
            return await self._element(cmd, frame, res)
        if cmd.verb == "open":
            return await self._open(cmd, res)
        if cmd.verb == "copy":
            return await self._copy(cmd, frame, res)
        return await self._input(cmd, frame)

    async def _input(self, cmd, frame) -> ExecResult:
        if cmd.verb == "type" and isinstance(self.backend, PacedBackend):
            self.backend.front = win.foreground()
        return await super().execute(cmd, frame)

    def _announce(self, cmd, frame) -> None:
        """Move the on-screen companion to where this line lands, or draw it."""
        a = dict(cmd.args)
        if cmd.verb in ELEMENT_REF_VERBS:
            el = a.pop("element")
            a.update(x=el["x"], y=el["y"], w=el["w"], h=el["h"])
        a.pop("ax_only", None)
        self.show({"verb": cmd.verb, "args": a, "size": (frame.width, frame.height), "display": frame.display})

    async def _work(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.uia.pool, fn, *args)

    async def _element(self, cmd, frame, res) -> ExecResult:
        if not self.live:
            res.posted_t = self.clock.now()
            return res
        seen = self.feed.lookup(cmd.args.get("table"), cmd.args["el"])
        if seen is None:
            res.error = "stale_target"
            return res
        if cmd.verb != "el_press" and win.foreground() != seen.hwnd and not win.activate(seen.hwnd):
            res.error = "stale_target"
            return res
        how = await self._work(self.uia.act, seen, cmd.verb)
        if self.killswitch.stopped:
            res.error = "stopped by kill switch"
            return res
        if how == "secure":
            res.error = "this is a password field: ask the user to type it themselves"
        elif how == "stale_target":
            res.error = how
        elif how in ("click", "focus_failed"):
            if cmd.args.get("ax_only"):
                res.error = AX_FOCUS_FAILED
            else:
                res.error = self._click_centre(seen, res)
        if res.error is None and cmd.verb == "el_type":
            await asyncio.sleep(0.03)
            typed = await self._input(Command("type", {"text": cmd.args["text"]}, cmd.raw), frame)
            res.events += typed.events
            res.error = typed.error
        res.posted_t = self.clock.now()
        res.injected = res.error is None
        return res

    def _click_centre(self, seen, res) -> str | None:
        x, y = (seen.rect[0] + seen.rect[2]) / 2, (seen.rect[1] + seen.rect[3]) / 2
        if win.pid_of(win.root_at(x, y)) != win.pid_of(seen.hwnd):
            return "another window covers it"
        events = [OSEvent("mouse_move", x, y), OSEvent("mouse_down", x, y), OSEvent("mouse_up", x, y)]
        try:
            for ev in events:
                self.backend.post(ev)
                res.events.append(ev)
                time.sleep(0.015)
        except OSError as exc:
            self.backend.post(OSEvent("mouse_up", x, y))
            return str(exc)
        return None

    async def _open(self, cmd, res) -> ExecResult:
        if self.live:
            try:
                res.opened_app = await self._work(self.apps.open, cmd.args["text"])
            except OpenError as exc:
                res.error = str(exc)
            except OSError as exc:
                res.error = f"Windows could not open it: {exc.strerror or exc}"
        res.posted_t = self.clock.now()
        res.injected = self.live and res.error is None
        return res

    async def _copy(self, cmd, frame, res) -> ExecResult:
        if self.live:
            a = cmd.args
            try:
                await asyncio.to_thread(copy_picture, frame.jpeg, (a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"]))
            except Exception as exc:
                res.error = f"could not copy the picture: {exc}"
        res.posted_t = self.clock.now()
        res.injected = self.live and res.error is None
        return res


def copy_picture(jpeg: bytes, box: tuple[int, int, int, int]) -> None:
    import win32clipboard
    from PIL import Image

    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    box = (box[0], box[1], min(box[2], img.width), min(box[3], img.height))
    out = io.BytesIO()
    img.crop(box).save(out, "BMP")
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_DIB, out.getvalue()[14:])  # without the file header
    finally:
        win32clipboard.CloseClipboard()



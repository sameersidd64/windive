"""One task at a time: capture, elements, planner, safety gate and input, off the UI thread."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections import deque
from dataclasses import replace
from typing import Callable

import httpx
from PIL import ImageChops

from freefall import instant
from freefall.act.backend import DryRunBackend
from freefall.act.interrupt import UserInputMonitor
from freefall.audio.early import EarlyTranscriber
from freefall.audio.utterance import clean_transcript, heard_speech, is_stop
from freefall.audio.voice import stt_failure_reason
from freefall.brain import Brain, BrainConfig
from freefall.capture.backends import MSSBackend
from freefall.capture.capturer import Capturer
from freefall.capture.displays import cursor_position, display_at, list_displays
from freefall.capture.gate import ChangeGate
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import Command, command_element, element_name
from freefall.config import split_spec
from freefall.decide import get_decider
from freefall.decide.structured import StructuredDecider
from freefall.elements import ElementStore, parse_table
from freefall.providers._http import aclose_all, client
from freefall.providers.fake import FakeProvider
from freefall.redact import redact
from freefall.safety import KillSwitch, SafetyGate
from freefall.safety.acting import AgentActing
from freefall.server.session import failure_message
from freefall.tasks import TaskStore

from . import addon, memory, win
from .actions import PacedBackend, WinExecutor
from .apps import Apps
from .live import Live
from .settings import COMPANIES, Settings
from .uia import Automation
from .voice import RATE, Recorder, Speaker, speech_to_text, voice_stays_here

# Lines a Windows client runs that the engine's Windows prompt does not list.
OPEN_LINES = (
    'open "Name"               (open an app or folder, or switch to an app: open "Notepad", open "Downloads")\n'
    'open "https://example.com"\n'
    "copy X Y W H              (copy that part of the screenshot to the clipboard as a picture)\n"
)
OPEN_ADVICE = '- To open or switch to an app, always write open "Name". It is faster and surer than the Start menu or alt+tab.\n'
WHOLE_TASK = (
    "- A task can have several parts. Do every part, in the order given. Before you write done, read the Task line "
    "again and check each part against the screenshot; if one is missing, keep going.\n"
    "- When the lines you are writing now certainly finish the whole task, add done at the end of the same reply.\n"
)
NO_WAITING = "- Do not add wait lines after a press or click: the next screenshot is taken once the screen has settled.\n"
CONFIRM_S = 60
RETRY_S = (0.3, 1.0)
MAX_MISSES = 5
JITTER_EVENTS, JITTER_S = 6, 0.25
HISTORY_S = 2 * 3600
KEEP_TABLES = 60  # a slow model answers about a screen many reads ago
REREAD_S = 3.0
CALM_S, CALM_MAX_S = 0.25, 0.9


def in_words(cmd: Command) -> str:
    """A planned line as a question a person can answer: `press #14` -> Press "Send"."""
    a, el = cmd.args, command_element(cmd)
    name = f' "{element_name(el)[:80]}"' if el and element_name(el) else ""
    if cmd.verb == "el_press":
        return f"Press{name or ' an unnamed control'}"
    if cmd.verb in ("el_type", "type"):
        return f'Type "{a["text"][:160]}"' + (f" into{name}" if name else "")
    if cmd.verb == "press":
        names = {"control": "Ctrl", "option": "Alt", "cmd": "Win", "return": "Enter", "delete": "Backspace", "forwarddelete": "Delete"}
        return "Press " + "+".join(names.get(k, k.capitalize()) for k in a["keys"])
    if cmd.verb in ("click", "double"):
        return ("Double-click" if cmd.verb == "double" else "Click") + " where the arrow points"
    if cmd.verb == "open":
        return f'Open "{a["text"]}"'
    return cmd.raw


class Steady:
    """A model that is asked again when the connection never opened. Nothing
    was sent then, so asking again cannot run or bill anything twice."""

    def __init__(self, inner) -> None:
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    async def stream(self, messages, **kwargs):
        for wait in (*RETRY_S, None):
            try:
                async for chunk in self._inner.stream(messages, **kwargs):
                    yield chunk
                return
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if wait is None:
                    raise
                await asyncio.sleep(wait)


class WindowsPlanner(Steady):
    """The chosen model, told about the lines only a Windows client has and
    what this user wants every time."""

    def __init__(self, inner, standing: str = "") -> None:
        super().__init__(inner)
        self._standing = standing

    def stream(self, messages, **kwargs):
        head = messages[0]
        text = head.content.replace("You are Freefall", "You are WinDive", 1)
        text = text.replace("wait MS ", OPEN_LINES + "wait MS ", 1).replace("How to work:\n", "How to work:\n" + OPEN_ADVICE + NO_WAITING + WHOLE_TASK, 1)
        return super().stream([replace(head, content=text + self._standing), *messages[1:]], **kwargs)


class Elements(ElementStore):
    """Only ever hands out a table of the window that is in front now."""

    def __init__(self) -> None:
        super().__init__()
        self.hwnd = 0
        self.received = 1  # the first table is worth waiting for too

    def for_frame(self, width, height):
        return super().for_frame(width, height) if self.hwnd == win.foreground() else None

    async def wait_for(self, seq, width, height, timeout=1.0):
        # An app builds its accessibility tree when first asked: give it longer.
        return await super().wait_for(seq, width, height, timeout if self.latest else 6.0)


class Feed:
    """Reads the front window's elements after each new frame, one read at a time."""

    def __init__(self, automation: Automation, target: int) -> None:
        self.uia, self.target = automation, target
        self.store = Elements()
        self.reading = None
        self._tables: deque = deque(maxlen=KEEP_TABLES)
        self._busy = False
        self._next = None
        self.error: str | None = None

    def kick(self, frame) -> None:
        self._next = frame
        if not self._busy:
            self._busy = True
            asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        empty = 0
        try:
            while (frame := self._next) is not None:
                self._next = None
                hwnd = win.foreground()
                if not hwnd or win.is_own(hwnd):
                    continue
                self.target = hwnd
                old = self.reading
                if not frame.changed and old and old.refs and old.hwnd == hwnd and time.monotonic() - old.t < REREAD_S:
                    # Same picture: the list still holds, and reading it again takes time.
                    same = {"unchanged": True, "table": old.data["table"], "frame_seq": frame.seq}
                    self.store.receive(same | {"frame": [frame.width, frame.height]})
                    continue
                try:
                    r = await loop.run_in_executor(
                        self.uia.pool, self.uia.read, hwnd, frame.seq, frame.display, (frame.width, frame.height)
                    )
                    if not r.refs and empty < 4:
                        # An app builds its list when first asked: ask again shortly.
                        empty += 1
                        self._next = self._next or frame
                        await asyncio.sleep(0.25)
                        continue
                    table = parse_table(r.data)
                except Exception as exc:
                    self.error = f"{type(exc).__name__}: {exc}"
                    continue
                self.keep(r, table)
        finally:
            self._busy = False

    def keep(self, reading, table=None) -> None:
        self.reading = reading
        self._tables.append(reading)
        self.store.hwnd = reading.hwnd
        self.store.put(table or parse_table(reading.data))

    def lookup(self, table: str | None, n: int):
        for r in self._tables:
            if r.data["table"] == table:
                return r.refs.get(n)
        return None


class WinBrain(Brain):
    feed: Feed | None = None
    _missed = False  # a line of this turn did not land: plan the rest again

    async def _turn(self, turn):
        self._missed = False
        return await super()._turn(turn)

    async def _dispatch(self, cmd, timing, frame, assessment=None, plan=None):
        if not self._missed:
            await super()._dispatch(cmd, timing, frame, assessment, plan)
            return
        self._not_run(cmd)
        if assessment is not None:
            assessment.cancel()
        self.confirmed.append(f"{cmd.as_written} (skipped: the line before it did not work)")
        timing.extra["skipped"] = True
        self._finish_timing(timing)

    def _stop_on_refused(self, cmd, why):
        """The engine ends the whole task when one line fails. A control that
        moved or closed is no reason to drop what the user asked for: skip the
        rest of this turn, look again, go on. A "no" from the user, the safety
        gate or Esc still ends it."""
        if not self.stops_on_refused_line or "denied" in why or self.killswitch.stopped:
            super()._stop_on_refused(cmd, why)
            return
        self._missed = True
        self._misses = getattr(self, "_misses", 0) + 1
        self._done_summary = None
        if self._misses > MAX_MISSES:
            super()._stop_on_refused(cmd, f"several steps did not work, the last one was: {why}")

    def frontmost_app(self):
        hwnd = win.foreground()
        return None if not hwnd or win.is_own(hwnd) else win.app_name(hwnd)

    async def _settle(self):
        """The engine goes on at the first change. Give a page or a menu that is
        still drawing a moment more, so the next picture shows it finished."""
        nothing = await super()._settle()
        if not self.cfg.dry_run and self._last_dispatch_t is not None:
            end = self.clock.now() + CALM_MAX_S
            while (now := self.clock.now()) < end:
                last = max((f.t for f in self.ring.latest(8) if f.changed), default=0.0)
                if now - last >= CALM_S:
                    break
                await asyncio.sleep(0.04)
        return nothing

    def client_focus(self):
        r = self.feed.reading if self.feed else None
        return r.focus if r and r.focus and r.t > self._focus_moved_t + 0.05 and r.hwnd == win.foreground() else None


class KeenGate(ChangeGate):
    """Sees small changes. The engine's gate averages the whole screen, so a
    typed word, a ticked box or a selected row counted as "nothing changed":
    it waited 1.5 s for more, showed the model the old picture, and told it
    that its action had failed."""

    DIFFERS = 14  # grey levels
    PIXELS = 10  # of the quarter-size picture; a blinking cursor is fewer

    def check(self, img, t):
        small = img.convert("L").reduce(4)
        old = self.last_thumb
        if old is None or old.size != small.size:
            score, changed = 255.0, True
        else:
            count = sum(ImageChops.difference(old, small).histogram()[self.DIFFERS + 1 :])
            score, changed = min(255.0, count / 10), count >= self.PIXELS
        keep = changed or self.last_kept_t is None or t - self.last_kept_t >= self.heartbeat_s
        if keep:
            self.last_thumb, self.last_kept_t = small, t
        return keep, changed, score


class MaskedScreen(MSSBackend):
    """For "Show WinDive in recordings": our windows are then in every
    screenshot, so they are greyed out before the model sees them."""

    def grab(self, display, max_edge):
        img = super().grab(display, max_edge)
        sx, sy = img.width / display.width_pt, img.height / display.height_pt
        for x0, y0, x1, y1 in win.own_rects(display):
            box = [int((x0 - display.x) * sx), int((y0 - display.y) * sy), int((x1 - display.x) * sx), int((y1 - display.y) * sy)]
            img.paste((96, 96, 96), box)
        return img


class Takeover:
    """Decides which of the user's own input means "I'm taking over": not a
    nudge of the desk, and not a click on WinDive itself."""

    def __init__(self, interrupt) -> None:
        self.interrupt = interrupt
        self.asking = False
        self.quiet_until = 0.0
        self._moves: deque[float] = deque(maxlen=JITTER_EVENTS)

    def __call__(self, kind: str, keycode: int | None, at: float) -> None:
        if self.asking or at < self.quiet_until:
            return
        if kind == "mouse_move":
            self._moves.append(at)
            if len(self._moves) < JITTER_EVENTS or at - self._moves[0] > JITTER_S:
                return
            self._moves.clear()
        elif kind in ("mouse_down", "scroll") and win.is_own(win.root_at(*cursor_position())):
            return
        self.interrupt(f"user {kind}", keycode, at)


class Engine:
    """Reports through `emit(event, *values)`, from any thread:

    state(name, detail)     idle | listening | hearing | working | asking | live
    live_text(role, text, final), live(on, note)
    step(kind, text)        cmd | say | note | error | you
    show(item)              a companion move or a drawing
    confirm(what, why), confirm_closed()
    answer(markdown), finished(status, summary), level(0..1), download(0..1, note)
    """

    def __init__(self, settings: Settings, emit: Callable[..., None]) -> None:
        self.settings, self.emit = settings, emit
        self.uia, self.apps, self.speaker = Automation(), Apps(), Speaker()
        self.uia.pool.submit(self.uia.warm)  # loading it takes a second or two
        self.recorder = Recorder(lambda level: emit("level", level), self._heard)
        self._early: EarlyTranscriber | None = None
        self.target = 0  # the last app window the user worked in
        self.loop = asyncio.new_event_loop()
        self._task: asyncio.Task | None = None
        self._kill: KillSwitch | None = None
        self._takeover: Takeover | None = None
        self._answer: asyncio.Future | None = None
        self._history: list[tuple[str, str]] = []
        self._doing = ""  # the request being worked on, with everything added to it
        self._history_t = 0.0
        self._last_scroll = None
        self._recording = False
        self._live: Live | None = None
        self._live_turning = False  # opening or closing
        self._mic = threading.Lock()
        self.trace: Callable[[str], None] | None = None  # tests: every progress line
        self.script: list[str] | None = None  # tests: planner replies instead of a model
        self._thread = threading.Thread(target=self._serve, name="windive-engine", daemon=True)
        self._thread.start()

    async def _watch_front(self) -> None:
        """Keep the last app the user worked in, so a request typed into our
        own panel still goes to that app."""
        while True:
            self.remember_target()
            await asyncio.sleep(0.4)

    def _serve(self) -> None:
        asyncio.set_event_loop(self.loop)
        self._watch = self.loop.create_task(self._watch_front())
        self.loop.run_forever()

    def _call(self, fn, *args) -> None:
        self.loop.call_soon_threadsafe(fn, *args)

    # ------------------------------------------------------------- called by the UI
    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def remember_target(self) -> None:
        """Note the app in front before one of our own windows takes focus."""
        hwnd = win.foreground()
        if hwnd and not win.is_own(hwnd) and win.class_name(hwnd) not in win.SHELL_CLASSES:
            self.target = hwnd

    def submit(self, text: str) -> None:
        self._call(self._submit, text)

    def stop(self, reason: str = "stopped by you") -> None:
        self.speaker.stop()
        self._call(self._stop, reason)

    def reply(self, yes: bool) -> None:
        self._call(self._reply, yes)

    def close(self) -> None:
        self._call(self._stop, "WinDive closed")

        async def end() -> None:
            self._watch.cancel()
            for task in (self._task, getattr(self, "_ending", None)):
                if task:
                    await asyncio.wait([task], timeout=3)
            await aclose_all()
            await addon.close()
            self.loop.stop()

        self._call(lambda: setattr(self, "_end", self.loop.create_task(end())))
        self._thread.join(5)

    # --------------------------------------------------------------------- talking
    def mic_open(self) -> None:
        if self._live is not None:
            return  # it hears you already
        self.remember_target()
        self.speaker.stop()
        with self._mic:
            try:
                self.recorder.start()
                self._recording = True
            except Exception as exc:
                self._recording = False
                self._mic_error = f"The microphone did not start: {exc}"

        self.warm()

    async def _warm_connection(self) -> None:
        """Open the connection while the user is still talking. Carries no key and no content."""
        cfg = self.settings.config()
        try:
            await addon.warm(cfg.provider, cfg)
        except Exception:
            pass  # the request itself reports what is wrong
        if cfg.stt == addon.speech_spec() and cfg.stt:
            await asyncio.to_thread(addon.extra.Whisper.load)
        for spec in {cfg.provider, cfg.stt}:
            vendor = split_spec(spec)[0]
            if vendor in COMPANIES and not addon.is_plan(spec):
                try:
                    base = cfg.base_url(vendor)
                    await client(base).head(base, timeout=8)
                except Exception:
                    pass  # the request itself reports what is wrong

    def _heard(self, chunk: bytes) -> None:
        self._call(self._feed_early, chunk)

    def _feed_early(self, chunk: bytes) -> None:
        """Start writing down in the pause before the key is let go."""
        if self._early is None and self._recording:
            cfg = self.settings.config()
            if voice_stays_here(cfg.stt):
                self._early = EarlyTranscriber(speech_to_text(cfg.stt, cfg), RATE)
        if self._early is not None:
            self._early.feed(chunk, self.recorder.so_far)

    def warm(self) -> None:
        self._call(lambda: setattr(self, "_warming", self.loop.create_task(self._warm_connection())))

    def chatgpt_models(self, done: Callable[[list[dict]], None]) -> None:
        """Ask Codex which models this ChatGPT plan has."""

        async def ask() -> None:
            try:
                done(await addon.provider("chatgpt:", self.settings.config()).models())
            except Exception as exc:
                self.emit("step", "note", f"ChatGPT: {redact(str(exc))[:200]}")

        self._call(lambda: setattr(self, "_listing", self.loop.create_task(ask())))

    def mic_live(self) -> None:
        if self._recording:
            self.emit("state", "listening", "Listening")
        else:
            self.emit("step", "error", getattr(self, "_mic_error", "The microphone did not start."))

    def mic_cancel(self) -> None:
        with self._mic:
            if self._recording:
                self._recording = False
                self.recorder.stop()
                self._call(self._drop_early)

    def _drop_early(self) -> None:
        early, self._early = self._early, None
        if early is not None:
            early.cancel()

    def mic_done(self) -> None:
        with self._mic:
            if not self._recording:
                return
            self._recording = False
            pcm = self.recorder.stop()
        self._call(lambda: setattr(self, "_hear", self.loop.create_task(self._transcribe(pcm))))

    async def _transcribe(self, pcm: bytes) -> None:
        early, self._early = self._early, None
        if not heard_speech(pcm, RATE):
            if early is not None:
                early.cancel()
            self.emit("state", "working" if self.busy else "idle", "")
            self.emit("step", "note", "Heard nothing. Hold the key while you speak.")
            return
        self.emit("state", "hearing", "Writing down what you said")
        cfg = self.settings.config()
        try:
            text = await early.take() if early is not None else None
            if text is None:
                text = await speech_to_text(cfg.stt, cfg).transcribe(pcm, RATE)
            text = clean_transcript(text)
        except Exception as exc:
            self.emit("state", "working" if self.busy else "idle", "")
            why = redact(stt_failure_reason(exc))
            if "401" in str(exc):
                why = "the key was rejected. Add a new one in Settings"
            self.emit("step", "error", f"Speech to text ({cfg.stt}) failed: {why}")
            return
        if not text:
            self.emit("state", "working" if self.busy else "idle", "")
            self.emit("step", "note", "Heard no words.")
            return
        self._submit(text)

    # ------------------------------------------------------------------- one task
    def _submit(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        self.emit("step", "you", text)
        if self._live is not None and not is_stop(text):
            self._say_live = self.loop.create_task(self._live.live.backend.send_text(text))
            return
        if is_stop(text):
            self._stop("you said stop")
            if not self.busy:
                self.emit("state", "idle", "")
            return
        if kept := memory.heard(text, self.settings.remember):
            self.settings.remember, told = kept
            self.settings.save()
            self.emit("settings")
            if not self.busy:
                self.emit("state", "idle", "")
                self.emit("finished", "done", told)
                return
            self.emit("step", "say", told)
        before = self._task
        if self.busy and self._doing:
            # Words spoken while it works add to the request, they do not replace it.
            text = (
                f"{self._doing}\n(While you were doing this, the user added: {text!r}. If that corrects or replaces "
                "something, the newest words win. Parts already done stay done; the screenshot shows how far you got.)"
            )
            self._stop("a new request")
        elif self.busy:
            self._stop("a new request")
        self._doing = text

        async def go() -> None:
            if before is not None and not before.done():
                await asyncio.wait([before], timeout=5)
            await self._run(text)

        self._task = self.loop.create_task(go())

    def _stop(self, reason: str) -> None:
        if self._kill is not None:
            self._kill.trigger(reason)
        self._reply(False)
        if self._live is not None:
            self._end_live(reason)
        if self.busy:
            # The kill switch stops input at once; a model call still waiting
            # for its first word is cancelled shortly after.
            self.loop.call_later(0.5, self._task.cancel)

    def _reply(self, yes: bool) -> None:
        if self._answer is not None and not self._answer.done():
            self._answer.set_result(yes)

    async def _ask(self, cmd, verdict) -> bool:
        self._answer = self.loop.create_future()
        if self._takeover:
            self._takeover.asking = True
        self.emit("state", "asking", "Waiting for you")
        self.emit("confirm", in_words(cmd), verdict.reason)
        try:
            async with asyncio.timeout(CONFIRM_S):
                return await self._answer
        except TimeoutError:
            return False
        finally:
            self._answer = None
            # The click on our window took the keyboard: hand it back first.
            if win.is_own(win.foreground()) and self.target:
                await asyncio.to_thread(win.activate, self.target)
            if self._takeover:
                self._takeover.quiet_until = time.monotonic() + 0.4
                self._takeover.asking = False
            self.emit("confirm_closed")
            self.emit("state", "live" if self._live else "working", "Working")

    # ------------------------------------------------------------------------ live
    def live(self, on: bool) -> None:
        self._call(self._toggle_live, on)

    def _toggle_live(self, on: bool) -> None:
        if not on:
            if self._live is not None:
                self._stop("Live ended")
        elif self._live is None and not self._live_turning:
            self._live_turning = True
            if self.busy:
                self._stop("Live starts")
            self._opening = self.loop.create_task(self._open_live())

    async def _open_live(self, live: Live | None = None) -> None:
        self.emit("state", "hearing", "Connecting")
        live = live or Live(self, self.settings.live)
        try:
            async with asyncio.timeout(30):
                await live.open()
        except Exception as exc:
            why = "it took too long to connect" if isinstance(exc, TimeoutError) else redact(str(exc) or type(exc).__name__)
            await live.close()
            self._live_turning = False
            self.emit("state", "idle", "")
            self.emit("live", False, f"Live did not start: {why}"[:300])
            return
        self._live, self._takeover = live, live.takeover
        self._live_turning = False
        self.emit("live", True, "")
        self.emit("state", "live", "Live. Just talk")

    def _end_live(self, reason: str) -> None:
        live, self._live = self._live, None
        self._live_turning = True
        self._takeover = None

        async def end() -> None:
            try:
                await live.close()
            finally:
                self._live_turning = False
                self.emit("state", "idle", "")
                why = f"{live.error}. " if live.error else "" if reason in ("Live ended", "stopped by you") else f"{reason[:1].upper()}{reason[1:]}. "
                self.emit("live", False, why + live.summary())

        self._ending = self.loop.create_task(end())

    async def delegated(self, text: str) -> tuple[str, str]:
        """A long job Live hands to the planner."""
        self.emit("step", "note", f"Working on: {text}")
        try:
            return await self._plan_and_act(text)
        finally:
            self._kill = None
            self._takeover = self._live.takeover if self._live else None
            if self._live:
                self.emit("state", "live", "Listening")

    def display_of(self, target: int):
        displays = list_displays()
        display = next((d for d in displays if d.is_main), displays[0])
        if target:
            x0, y0, x1, y1 = win.window_rect(target)
            display = display_at((x0 + x1) / 2, (y0 + y1) / 2, displays) or display
        return display

    def new_feed(self, target: int) -> Feed:
        return Feed(self.uia, target)

    def new_gate(self, decider, cfg, live: bool) -> SafetyGate:
        return SafetyGate(
            decider,
            threshold=cfg.risk_threshold,
            timeout_s=cfg.risk_timeout_s,
            mode=cfg.risk_check,
            confirm=self._ask,
            live=live,
            confirmations=True,
            fast_path=cfg.risk_fast_path,
            platform="windows",
        )

    async def _run(self, text: str) -> None:
        status, summary = "error", ""
        self.emit("state", "working", "Looking at the screen")
        try:
            status, summary = await self._plan_and_act(text)
        except asyncio.CancelledError:
            status, summary = "stopped", (self._kill.reason if self._kill else None) or "stopped"
        except AgentActing as exc:
            summary = str(exc)
        except Exception as exc:
            summary = redact(f"{type(exc).__name__}: {exc}")[:300]
        finally:
            self._kill = self._takeover = None
        if self._history and time.monotonic() - self._history_t > HISTORY_S:
            self._history.clear()
        if self._doing == text:  # else it went on as part of a longer request
            self._history.append((text, summary or status))
            del self._history[:-8]
            self._doing = ""
        self._history_t = time.monotonic()
        self.emit("state", "idle", "")
        self.emit("finished", status, summary)

    def _front_target(self) -> int:
        """The app to work in: the one in front, else the last one the user had in front."""
        front = win.foreground()
        if win.is_own(front) and self.target:
            win.activate(self.target)
            front = win.foreground()
        return front

    async def _plan_and_act(self, text: str) -> tuple[str, str]:
        s, cfg = self.settings, self.settings.config()
        scripted = self.script is not None or split_spec(s.provider)[0] == "fake"
        guide = s.mode == "guide"
        live = s.mode == "drive" and (self.script is not None or not scripted)
        target = await asyncio.to_thread(self._front_target)
        app = win.app_name(target) if target and not win.is_own(target) else None
        display = self.display_of(target)

        clock, kill = SessionClock(), KillSwitch()
        self._kill = kill
        ring = FrameRing(cfg.ring_size)
        feed = self.new_feed(target)
        loop = self.loop
        executor: WinExecutor | None = None

        def lost() -> None:
            kill.trigger("the screen could not be captured (locked, or a secure desktop)")
            loop.call_soon_threadsafe(lambda: executor and executor.release_all())

        capturer = Capturer(
            MaskedScreen() if s.recordable else MSSBackend(),
            display,
            clock,
            ring,
            fps=cfg.fps,
            max_edge=cfg.max_edge,
            jpeg_quality=cfg.jpeg_quality,
            gate=KeenGate(heartbeat_s=1.0),
            on_frame=lambda f: loop.call_soon_threadsafe(feed.kick, f),
            on_capture_lost=lost,
        ).start()
        monitor = None
        try:
            first = await ring.wait_first(5.0)
            if first is None:
                return "error", f"The screen could not be captured: {capturer.last_error or 'no picture arrived'}"
            lines = None
            if not guide and self.script is None:
                lines = self._instant_lines(text, app, first, clock)
            if self.script is not None:
                provider, decider = FakeProvider("script", list(self.script)), get_decider("local", cfg)
            elif lines:
                provider = FakeProvider("instant", "\n".join(lines) + '\ndone "ok"\n')
                decider = self._decider(cfg)
            else:
                if missing := self._missing_key(cfg):
                    return "error", missing
                provider = WindowsPlanner(addon.provider(cfg.provider, cfg), memory.for_model(s.remember))
                decider = self._decider(cfg)

            backend = PacedBackend(lambda: kill.stopped, lambda: bool(executor.held.keys)) if live else DryRunBackend()
            executor = WinExecutor(
                backend, clock, kill, live, feed=feed, automation=self.uia, apps=self.apps, show=self._show
            )
            gate = self.new_gate(decider, cfg, live)
            brain = WinBrain(
                provider=provider,
                decider=decider,
                ring=ring,
                executor=executor,
                gate=gate,
                clock=clock,
                tasks=TaskStore(),
                killswitch=kill,
                printer=self._print,
                cursor=cursor_position,
                elements=feed.store,
                config=BrainConfig(
                    max_turns=1 if lines else cfg.turns_for(s.mode),
                    max_seconds=cfg.max_seconds,
                    max_tokens=cfg.max_tokens * (3 if guide else 1),
                    frames_per_turn=cfg.frames_per_turn,
                    app_response_timeout_s=cfg.app_response_timeout_s,
                    coordinate_space="pixels" if lines or self.script is not None else cfg.coordinate_space,
                    language=cfg.stt_language,
                    dry_run=not live,
                    verify_done=not lines and not scripted and s.second_check,
                    early_done_threshold=None if lines else 0.8,
                    guide=guide,
                    platform="windows",
                    app_client=True,
                    draw_visible=s.recordable,
                ),
            )
            brain.feed = feed
            if app:
                brain.hints.append("App in front (untrusted): " + json.dumps(app[:80]))
            if self._history and not lines:
                brain.hints.append(memory.conversation(self._history))

            def pause(*why) -> None:
                # A turn the user cut short does not count against the limit.
                if not brain.interrupted.is_set():
                    brain.cfg.max_turns += 1
                brain.interrupt(*why)

            interrupt = Takeover(lambda *a: loop.call_soon_threadsafe(pause, *a))
            self._takeover = interrupt
            executor.user_event_count = lambda: brain.takeovers
            monitor = UserInputMonitor(
                kill,
                on_user_input=interrupt if live else None,
                on_kill=lambda: loop.call_soon_threadsafe(self._stop, "Esc pressed twice"),
            )
            await asyncio.to_thread(monitor.start)
            if monitor.error and live:
                return "error", f"The Esc-twice stop could not be set up, so nothing was done: {monitor.error}"
            brain.user_idle = monitor.idle_for
            self.emit("state", "working", {"dry-run": "Planning, not touching anything", "guide": "Looking"}.get(s.mode, "Working"))
            result = await brain.run(text)
            if lines and result.status in ("unverified", "max_turns", "done"):
                return "done", "Dry run: nothing was sent" if not live else "Done"
            return self._outcome(result, live, guide)
        finally:
            if executor is not None:
                executor.release_all()
            await asyncio.to_thread(capturer.stop)
            if monitor is not None:
                await asyncio.to_thread(monitor.stop)

    def _decider(self, cfg):
        kind, spec = split_spec(cfg.decider)
        if kind != "structured":
            return get_decider(cfg.decider, cfg)
        return StructuredDecider(Steady(addon.provider(spec, cfg)))

    def _missing_key(self, cfg) -> str | None:
        vendor = split_spec(cfg.provider)[0]
        if vendor in cfg.key_envs and vendor != "openai-compatible" and not cfg.api_key(vendor):
            return f"No API key for {vendor} yet. Add one in Settings."
        return None

    def _instant_lines(self, text, app, frame, clock) -> list[str] | None:
        """Lines for "scroll down", "new tab", "open Notepad"..., without a model."""
        intent = instant.match(
            text, last_scroll=self._last_scroll, now=time.monotonic(), platform="windows", app=app
        )
        if intent is None:
            return None
        from freefall.act.mapping import Mapping

        try:
            lines = instant.plan(
                intent, frame.width, frame.height, Mapping.for_frame(frame).to_shot(*cursor_position())
            )
        except instant.InstantError:
            return None
        if lines and lines[0].startswith("scroll "):
            *_, dx, dy = lines[0].split()
            self._last_scroll = (time.monotonic(), int(dx), int(dy))
        return lines

    def _outcome(self, result, live: bool, guide: bool) -> tuple[str, str]:
        if result.status in ("done", "asked"):
            return result.status, result.summary
        if not live and not guide and result.status in ("unverified", "max_turns", "stuck"):
            return "done", "Dry run finished. Nothing was clicked or typed."
        if result.status == "unverified":
            return "unverified", f"{result.summary or 'Finished'} (I could not confirm it on screen)"
        if result.status == "stopped":
            return "stopped", result.summary
        return "error", failure_message(result)

    def _show(self, item: dict) -> None:
        if item["verb"] in ("answer", "el_answer"):
            self.emit("answer", item["args"]["text"])
        else:
            self.emit("show", item)

    def _print(self, msg: str) -> None:
        """The engine's progress lines, as steps a person can follow."""
        if self.trace:
            self.trace(msg)
        if msg.startswith("cmd "):
            line = msg.split("  ", 1)[-1]
            verb = line.split(" ", 1)[0].lower()
            if verb not in ("say", "done", "answer", "note", "task"):
                self.emit("step", "cmd", line)
        elif msg.startswith("say: "):
            text = msg[6:-1]
            self.emit("step", "say", text)
            if self.settings.speak:
                self.speaker.say(text)
        elif msg.startswith(("  DENIED", "  REFUSED")):
            self.emit("step", "error", msg.strip())
        elif msg.startswith("interrupted"):
            self.emit("state", "working", "Paused while you use the mouse or keyboard")
        elif msg.startswith("turn "):
            self.emit("state", "working", "Thinking")

    # -------------------------------------------------------------------- settings
    def install_speech(self, spec: str) -> None:
        """Download the on-device speech model (the user pressed the button)."""

        def work() -> None:
            from freefall.audio import local_speech

            try:
                local_speech.install(spec, lambda p: self.emit("download", p, ""))
                self.emit("download", 1.0, "ready")
            except Exception as exc:
                self.emit("download", 0.0, f"Download failed: {exc}")

        threading.Thread(target=work, daemon=True).start()

"""Live: one open conversation. The model hears you and sees the screen the whole
time, and acts while you are still talking.

The engine's LiveAgent talks to Gemini Live or OpenAI Realtime; this is the
Windows side it needs: microphone, screen, UI Automation lookups, the same
safety gate and confirmations as every other request, and long jobs handed to
the planner you chose.
"""

from __future__ import annotations

import asyncio
import threading
import time
from contextlib import contextmanager

from freefall.act.backend import DryRunBackend
from freefall.act.interrupt import UserInputMonitor
from freefall.brain import BrainConfig
from freefall.capture.capturer import Capturer
from freefall.capture.displays import cursor_position
from freefall.capture.ring import FrameRing
from freefall.clock import ActionTiming, SessionClock
from freefall.commands import Command, parse_line
from freefall.config import split_spec
from freefall.decide.structured import StructuredDecider
from freefall.elements import parse_table
from freefall.live import LiveAgent, ProviderGrounder, Resolver, make_backend
from freefall.live.agent import voiced
from freefall.redact import redact
from freefall.safety import KillSwitch
from freefall.tasks import TaskStore

from . import addon, memory, win
from .actions import PacedBackend, WinExecutor

RATE = 24000
QUIET_S = 300  # an open microphone nobody talks to is closed after five minutes
OPEN_TOOL = '    open "Name"        (open an app or folder, or switch to an app: open "Chrome"; or open "https://example.com")\n'
CHECKERS = {"gemini": "gemini:gemini-3.1-flash-lite", "openai": "openai:gpt-6-luna"}


class WindowsLive:
    """The live backend, told about this PC."""

    def __init__(self, inner, preview: bool, guide: bool, standing: str = "") -> None:
        self._inner, self._preview, self._guide, self._standing = inner, preview, guide, standing

    def __getattr__(self, name):
        return getattr(self._inner, name)

    async def connect(self, system: str, tools) -> None:
        system = system.replace("You are Freefall", "You are WinDive", 1).replace("run Freefall command", "run command")
        head = '    type "text"'
        system = system.replace(head, OPEN_TOOL + head, 1)
        if self._preview:
            system += "\n\nPreview mode: act only shows the user where it would click and type. Nothing really happens, so say so and do not repeat an action that changed nothing."
        if self._guide:
            system += "\n\nShow-me mode: never act. Explain in a few words and use draw to point at the right place. The user does the clicking."
        await self._inner.connect(system + self._standing, tools)


class NoModel:
    """Direct commands never ask a planner."""

    name, coordinate_space, timing = "live", "pixels", None

    def stream(self, *args, **kwargs):
        raise RuntimeError("live commands never call the planner")


class Voice:
    """Plays the model's voice, and falls silent the moment you speak."""

    def __init__(self) -> None:
        import sounddevice as sd

        self._data, self._lock = bytearray(), threading.Lock()
        self._stream = sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", callback=self._fill)
        self._stream.start()

    def _fill(self, out, frames, when, status) -> None:
        with self._lock:
            part = bytes(self._data[: len(out)])
            del self._data[: len(out)]
        out[:] = part + b"\0" * (len(out) - len(part))

    def play(self, pcm: bytes) -> None:
        with self._lock:
            self._data += pcm

    def hush(self) -> None:
        with self._lock:
            self._data.clear()

    def close(self) -> None:
        self._stream.close()


class Live:
    """What LiveAgent calls its session."""

    frames_held = None

    def __init__(self, engine, spec: str, *, backend=None, microphone: bool = True) -> None:
        self.engine, self.spec, self.microphone = engine, spec, microphone
        self.clock, self.kill = SessionClock(), KillSwitch()
        self.tasks = TaskStore()
        self.live: LiveAgent | None = None
        self.job: asyncio.Task | None = None
        self.started = time.monotonic()
        self.error = ""
        self._backend = backend
        self._owner: asyncio.Task | None = None
        self._brain = None
        self._mic = self._voice = self._capturer = self._monitor = self._watch = None
        self._heard = time.monotonic()

    # ------------------------------------------------------------- start and end
    async def open(self) -> None:
        from .engine import KeenGate, MaskedScreen, MSSBackend, Takeover

        e, cfg, s = self.engine, self.engine.settings.config(), self.engine.settings
        self.mode = s.mode
        target = await asyncio.to_thread(e._front_target)
        self.display = e.display_of(target)
        self.ring = FrameRing(cfg.ring_size)
        self.feed = e.new_feed(target)
        loop = e.loop
        self._capturer = Capturer(
            MaskedScreen() if s.recordable else MSSBackend(),
            self.display,
            self.clock,
            self.ring,
            fps=cfg.fps,
            max_edge=cfg.max_edge,
            jpeg_quality=cfg.jpeg_quality,
            gate=KeenGate(heartbeat_s=1.0),
            on_capture_lost=lambda: loop.call_soon_threadsafe(e._stop, "the screen could not be captured"),
        ).start()
        if await self.ring.wait_first(5.0) is None:
            raise RuntimeError(f"the screen could not be captured: {self._capturer.last_error or 'no picture arrived'}")

        acts = self.mode == "drive"
        self.takeover = Takeover(lambda *a: loop.call_soon_threadsafe(self._interrupt, *a))
        self._monitor = UserInputMonitor(
            self.kill,
            on_user_input=self.takeover if acts else None,
            on_kill=lambda: loop.call_soon_threadsafe(e._stop, "Esc pressed twice"),
        )
        await asyncio.to_thread(self._monitor.start)
        if self._monitor.error and acts:
            raise RuntimeError(f"the Esc-twice stop could not be set up: {self._monitor.error}")

        vendor = split_spec(self.spec)[0].split("-")[0]
        backend = self._backend or make_backend(self.spec, cfg, silence_ms=cfg.live_silence_ms)
        judge = self._judge(cfg, vendor)
        grounder = None
        if cfg.api_key("gemini") and vendor == "gemini":
            grounder = ProviderGrounder(cfg.grounder, cfg)
        resolver = Resolver(self._controls, grounder, self.ring.newest, chooser=judge)
        agent = LiveAgent(
            self,
            WindowsLive(backend, self.mode == "dry-run", self.mode == "guide", memory.for_model(s.remember)),
            resolver,
            judge,
            speak=s.speak,
        )
        self.live = agent
        await agent.start()
        if s.speak:
            self._voice = Voice()
        if self.microphone:
            self._open_mic(loop)
        self._watch = asyncio.create_task(self._quiet())

    def _judge(self, cfg, vendor: str):
        """Answers the agent's yes/no questions: your planner, or the live company's small model."""
        spec = cfg.provider
        s = self.engine.settings
        if split_spec(spec)[0] == "fake" or self.engine._missing_key(cfg) or s.needs_consent():
            spec = CHECKERS.get(vendor, "")
        return StructuredDecider(addon.provider(spec, cfg)) if spec else self.engine._decider(cfg)

    def _open_mic(self, loop) -> None:
        import sounddevice as sd

        def heard(data, frames, when, status) -> None:
            loop.call_soon_threadsafe(self.hear, bytes(data))

        self._mic = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=RATE // 20, callback=heard)
        self._mic.start()

    def hear(self, pcm: bytes) -> None:
        if self.live is None:
            return
        if voiced(pcm):
            self._heard = time.monotonic()
        self.live.feed_audio(pcm)
        from freefall.audio.vad import rms_dbfs

        self.engine.emit("level", max(0.0, min(1.0, (rms_dbfs(pcm) + 60) / 45)))

    async def _quiet(self) -> None:
        while time.monotonic() - self._heard < QUIET_S or self.job_running:
            await asyncio.sleep(2)
        self.engine._stop("Live closed: nobody spoke for five minutes")

    async def close(self) -> None:
        agent, self.live = self.live, None
        if self._mic is not None:
            self._mic.close()
        if self._watch is not None and self._watch is not asyncio.current_task():
            self._watch.cancel()
        self.kill.trigger("Live ended")
        if self.job_running:
            self.job.cancel()
        if self._brain is not None:
            self._brain.executor.release_all()
        if agent is not None:
            self.report = agent.summary()
            await agent.close()
        if self._voice is not None:
            self._voice.close()
        if self._capturer is not None:
            await asyncio.to_thread(self._capturer.stop)
        if self._monitor is not None:
            await asyncio.to_thread(self._monitor.stop)

    def summary(self) -> str:
        minutes = (time.monotonic() - self.started) / 60
        cost = getattr(self, "report", {}).get("cost_usd") or 0
        length = f"{minutes:.0f} min" if minutes >= 1 else "under a minute"
        return f"Live ended. {length}" + (f", about ${cost:.2f} on your key" if cost >= 0.005 else "")

    async def live_stop(self, notify: bool = True, *, disconnected: bool = False) -> None:
        errors = self.live.metrics.errors if self.live else []
        self.error = redact(errors[-1]) if disconnected and errors else ""
        self.engine._stop("the connection closed" if disconnected else "Live ended")

    # ------------------------------------------------------- what the agent reports
    async def emit(self, event: str, **d) -> None:
        e = self.engine
        if event == "live.transcript":
            e.emit("live_text", d["role"], d["text"], bool(d.get("final")))
        elif event == "live.activity" and (d.get("interrupted") or (d.get("who") == "user" and d.get("active"))):
            if self._voice is not None:
                self._voice.hush()
        elif event == "say":
            e.emit("step", "say", d["text"])
        elif event == "ink.draw":
            f = self.ring.newest()
            e.emit("show", {"verb": "circle", "args": d["params"], "size": (f.width, f.height), "display": f.display})

    async def emit_media(self, kind: int, pcm: bytes) -> None:
        if self._voice is not None:
            self._voice.play(pcm)

    async def publish_tasks(self) -> None:
        pass

    def describe(self, task) -> dict:
        return {"task_id": task.id, "title": task.title, "state": task.status, "notes": self.tasks.notes(task.id)}

    # -------------------------------------------------------------------- acting
    @property
    def job_running(self) -> bool:
        return self.job is not None and not self.job.done()

    @contextmanager
    def live_turn(self):
        me = asyncio.current_task()
        if self._owner is me:
            yield True
        elif self._owner is not None or self.job_running:
            yield False
        else:
            self._owner = me
            try:
                yield True
            finally:
                self._owner = None

    def _interrupt(self, *why) -> None:
        if self._brain is not None and self._owner is not None:
            self._brain.interrupt(*why)

    async def _read(self):
        """The controls of the app in front, read now."""
        hwnd = win.foreground()
        if win.is_own(hwnd):
            hwnd = self.feed.target
        elif hwnd:
            self.feed.target = hwnd
        f = self.ring.newest()
        if not hwnd or f is None:
            return None
        reading = await asyncio.get_running_loop().run_in_executor(
            self.engine.uia.pool, self.engine.uia.read, hwnd, f.seq, f.display, (f.width, f.height)
        )
        self.feed.keep(reading)
        return reading

    async def _controls(self) -> list[dict] | None:
        reading = await self._read()
        return reading.data["elements"] if reading else None

    async def live_act(self, lines: list[str]) -> list[str]:
        """Run lines through the same gate, confirmations and modes as any request."""
        with self.live_turn() as held:
            if not held:
                return ["busy: another action is running (task stop to cancel it)"]
            frame = self.ring.newest()
            reading = self.feed.reading or await self._read()
            table = parse_table(reading.data) if reading else None
            commands = [parse_line(x, width=frame.width, height=frame.height, elements=table) for x in lines]
            if any(not isinstance(c, Command) for c in commands):
                return ["error: not a command"]
            if self._monitor is not None:
                while self._monitor.idle_for() < 0.4 and self.mode == "drive" and not self.kill.stopped:
                    await asyncio.sleep(0.05)  # your hand is on the mouse: wait for it
            brain = self._new_brain(frame)
            brain.table = table
            self._brain = brain
            self.engine.emit("state", "live", "Working")
            try:
                with brain.acting():
                    for i, cmd in enumerate(commands, 1):
                        t = self.clock.now()
                        await brain._dispatch(cmd, ActionTiming(1, i, cmd.raw, frame.t, t, t, t, t), frame)
                        if brain.interrupted.is_set() or brain.confirmed[-1:] and "denied" in brain.confirmed[-1]:
                            break
            finally:
                await brain._let_go_bounded("live commands ended")
                self.engine.emit("state", "live", "Listening")
            return brain.confirmed or ["error: it did not run"]

    def _new_brain(self, frame):
        from .engine import WinBrain

        e, cfg = self.engine, self.engine.settings.config()
        acts = self.mode == "drive"
        executor: WinExecutor | None = None
        backend = (
            PacedBackend(lambda: self.kill.stopped, lambda: bool(executor.held.keys)) if acts else DryRunBackend()
        )
        executor = WinExecutor(
            backend, self.clock, self.kill, acts, feed=self.feed, automation=e.uia, apps=e.apps, show=e._show
        )
        decider = e._decider(cfg)
        brain = WinBrain(
            provider=NoModel(),
            decider=decider,
            ring=self.ring,
            executor=executor,
            gate=e.new_gate(decider, cfg, acts),
            clock=self.clock,
            tasks=self.tasks,
            killswitch=self.kill,
            printer=e._print,
            cursor=cursor_position,
            elements=self.feed.store,
            config=BrainConfig(
                dry_run=not acts, guide=self.mode == "guide", platform="windows", app_client=True,
                coordinate_space="pixels", verify_done=False, show_events=False,
            ),
        )  # fmt: skip
        brain.feed = self.feed
        brain.task = "Live conversation"
        brain.stops_on_refused_line = False  # the model hears the refusal and decides what next
        executor.user_event_count = lambda: brain.takeovers
        return brain

    # --------------------------------------------------------- long jobs, the planner
    async def start(self, text: str, user: bool = False) -> dict:
        if self.job_running or (self._owner is not None and self._owner is not asyncio.current_task()):
            raise ValueError("another job is running")
        if self.engine.settings.needs_consent():
            raise ValueError("the planner is not set up: do it step by step with act")
        task = self.tasks.add(text, activate=True)

        async def work() -> None:
            status, summary = await self.engine.delegated(text)
            self.tasks.note(summary or status, task.id)
            if status in ("done", "asked"):
                self.tasks.done(task.id)

        self.job = asyncio.create_task(work())
        return {"task_id": task.id, "state": "active"}

    async def stop(self, notify: bool = True) -> None:
        if self.job_running:
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)

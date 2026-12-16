"""The engine as a child process of the interface: one JSON object per line on
stdin and stdout. No port is opened, so nothing else on the PC can talk to it."""

from __future__ import annotations

import io
import json
import sys
import threading
import time

from freefall.audio import local_speech
from freefall.config import split_spec

from . import __version__, addon, catalog, chatgpt, win
from .engine import Engine
from .hotkey import Hotkey
from .settings import COMPANIES, HOTKEYS, LIVE_MODELS, LOCAL_SPEECH, LOCAL_VENDORS, Settings, key_source, save_key
from .voice import ClapListener


class Server:
    def __init__(self, out) -> None:
        self.out, self.lock = out, threading.Lock()
        self.settings = Settings.load()
        self.level_at = 0.0
        self.chatgpt: list[dict] = []
        self.engine = Engine(self.settings, self.emit)
        self.key: Hotkey | None = None
        self.claps: ClapListener | None = None

    # -------------------------------------------------------------------- out
    def send(self, event: str, **data) -> None:
        line = json.dumps({"event": event, **data}, ensure_ascii=False)
        with self.lock:
            try:
                self.out.write(line + "\n")
                self.out.flush()
            except (OSError, ValueError):
                pass  # the interface is gone; stdin closes next

    def emit(self, event: str, *v) -> None:
        if event == "settings":
            self.send_settings()
        elif event == "level":
            if time.monotonic() - self.level_at < 0.04:
                return
            self.level_at = time.monotonic()
            self.send("level", value=round(v[0], 3))
        elif event == "show":
            item = dict(v[0])
            d = item.pop("display")
            if d is not None:
                at = {"x": d.x, "y": d.y, "width": d.width_pt, "height": d.height_pt}
                self.send("show", **item, display=at)
        elif event == "download":
            self.send("download", part=v[0], note=v[1])
            if v[1] == "ready":
                self.send_settings()
        else:
            names = {
                "state": ("name", "detail"),
                "step": ("kind", "text"),
                "confirm": ("what", "why"),
                "confirm_closed": (),
                "live": ("on", "note"),
                "live_text": ("role", "text", "final"),
                "answer": ("text",),
                "finished": ("status", "summary"),
            }[event]
            self.send(event, **dict(zip(names, v)))

    def send_settings(self) -> None:
        s = self.settings
        cfg = s.config()
        vendor = split_spec(s.provider)[0]
        free = vendor in LOCAL_VENDORS or addon.is_plan(s.provider)
        speech = local_speech.MODELS[LOCAL_SPEECH]
        self.send(
            "settings",
            version=__version__,
            values={
                k: getattr(s, k)
                for k in (
                    "provider", "second_check", "stt", "language", "speak", "hotkey", "mode", "clap", "dive",
                    "recordable", "calm", "live", "remember",
                )
            },  # fmt: skip
            hotkeys=HOTKEYS,
            extras=addon.choices(self.chatgpt),
            vendor=vendor,
            needsKey=not free,
            hasKey=free or bool(cfg.api_key(vendor)),
            keySource=key_source(vendor),
            sttUsed=cfg.stt,
            speechReady=bool(addon.speech_spec()) or local_speech.installed(LOCAL_SPEECH),
            speechMB=sum(f[1] for f in speech.files.values()) // 1_000_000,
            live={
                "models": [{"spec": k, "name": v} for k, v in LIVE_MODELS.items()],
                "vendor": s.live_vendor,
                "who": COMPANIES[s.live_vendor],
                "hasKey": bool(cfg.api_key(s.live_vendor)),
                "keySource": key_source(s.live_vendor),
                "agreed": s.live_agreed,
            },
            consent=[
                {"who": COMPANIES.get(v, v), "gets": gets}
                for v, gets in s.receivers(cfg).items()
                if s.needs_consent()
            ],
        )

    # --------------------------------------------------------------------- in
    def bind(self) -> None:
        if self.key:
            self.key.stop()
        e = self.engine

        def allowed() -> bool:
            return not self.settings.needs_consent()

        def pressed() -> None:
            if self.claps:
                self.claps.paused = True
            if allowed():
                e.mic_open()

        def done(fn) -> None:
            fn()
            if self.claps:
                self.claps.paused = False

        self.key = Hotkey(
            self.settings.hotkey,
            pressed=pressed,
            held=lambda: e.mic_live() if allowed() else self.send("open"),
            released=lambda: done(e.mic_done),
            tapped=lambda: (done(e.mic_cancel), self.send("toggle")),
        ).start()
        if self.key.error:
            self.send("step", kind="error", text=self.key.error)

    def listen(self) -> None:
        if self.claps:
            self.claps.stop()
            self.claps = None
        if self.settings.clap:
            self.claps = ClapListener(self.settings.clap, lambda: self.send("clap")).start()
            if self.claps.error:
                self.send("step", kind="error", text=self.claps.error)

    def handle(self, m: dict) -> None:
        op, e, s = m.get("op"), self.engine, self.settings
        if op == "submit":
            if not s.needs_consent():
                e.submit(str(m.get("text", ""))[:4000])
        elif op == "stop":
            e.stop()
        elif op == "reply":
            e.reply(m.get("yes") is True)
        elif op == "warm":
            if not s.needs_consent():
                e.warm()
        elif op == "focus":
            hwnd = m.get("window")
            if type(hwnd) is int and win.is_own(hwnd):
                win.activate(hwnd)
        elif op == "mic":
            if s.needs_consent():
                return
            if m.get("down") is True:
                e.mic_open()
                e.mic_live()
            else:
                e.mic_done()
        elif op == "settings":
            before = (s.hotkey, s.clap)
            s.patch(m.get("values") or {})
            if s.hotkey != before[0]:
                self.bind()
            if s.clap != before[1]:
                self.listen()
            self.send_settings()
        elif op == "agree":
            s.consent = sorted({*s.consent, *s.receivers()})
            s.save()
            self.send_settings()
        elif op == "live":
            on = m.get("on") is True
            if not on or (s.live_agreed and s.config().api_key(s.live_vendor)):
                e.live(on)
        elif op == "agree_live":
            s.consent = sorted({*s.consent, f"live:{s.live_vendor}"})
            s.save()
            self.send_settings()
        elif op == "key":
            vendor = s.live_vendor if m.get("live") is True else split_spec(s.provider)[0]
            save_key(vendor, str(m.get("key", "")).strip())
            self.send_settings()
        elif op == "models":
            if not self.chatgpt and chatgpt.installed():
                e.chatgpt_models(self.have_chatgpt)
            threading.Thread(target=self.models, args=(m.get("refresh") is True,), daemon=True).start()
        elif op == "speech":
            e.install_speech(LOCAL_SPEECH)

    def have_chatgpt(self, models: list[dict]) -> None:
        self.chatgpt = models
        self.send_settings()

    def models(self, refresh: bool) -> None:
        try:
            self.send("models", models=catalog.load(refresh), error="")
        except Exception as exc:
            self.send("models", models=[], error=f"The model list could not be loaded: {exc}")

    def run(self, lines) -> None:
        self.send_settings()
        self.bind()
        self.listen()
        self.send("ready")
        if not self.settings.needs_consent():
            self.engine.warm()
        for line in lines:
            try:
                self.handle(json.loads(line))
            except Exception as exc:
                self.send("step", kind="error", text=f"{type(exc).__name__}: {exc}")
        # stdin closed: the interface quit or crashed. Let go of everything.
        if self.key:
            self.key.stop()
        if self.claps:
            self.claps.stop()
        self.engine.close()


def main() -> int:
    out = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")
    lines = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8")
    sys.stdout = sys.stderr  # nothing else may write on the wire
    Server(out).run(lines)
    return 0

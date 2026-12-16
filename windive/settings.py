"""Settings (a JSON file) and API keys (Windows Credential Manager, never the file)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from freefall.config import DEFAULT_KEY_ENVS, Config, split_spec

from . import addon, chatgpt

HOME = Path(os.environ.get("WINDIVE_HOME") or Path.home() / ".windive")
OPENROUTER_DEFAULT = "openrouter:google/gemini-3.1-flash-lite"

LOCAL_VENDORS = {"ollama", "lmstudio", "vllm", "fake"}
COMPANIES = {
    "openrouter": "OpenRouter (and the company that runs the model you picked)",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Google",
    "deepseek": "DeepSeek",
    "vercel": "Vercel AI Gateway (and the company that runs the model)",
    "openai-compatible": "the OpenAI-compatible server you set up",
}
LOCAL_SPEECH = "whisper:small"
LIVE_MODELS = {
    "gemini-live:gemini-4-live": "Gemini 4 Live",
    "openai-realtime:gpt-realtime-2.1": "GPT Realtime 2.1",
    "openai-realtime:gpt-realtime-2.1-mini": "GPT Realtime 2.1 mini",
}
COMPANIES[chatgpt.VENDOR] = "OpenAI, through your ChatGPT sign-in in Codex"
if addon.extra:
    COMPANIES[addon.extra.VENDOR] = addon.extra.COMPANY
HOTKEYS = ["Ctrl+Space", "Ctrl+Shift+Space", "Alt+Shift+Space", "Ctrl+Alt+D", "F9"]


@dataclass
class Settings:
    provider: str = OPENROUTER_DEFAULT
    second_check: bool = True  # ask a model, not only word rules, whether a step is risky or done
    stt: str = "auto"  # auto | vendor:model
    language: str = ""  # ISO 639-1, "" = detect
    speak: bool = False
    hotkey: str = "Ctrl+Space"
    mode: str = "dry-run"  # dry-run | drive | guide
    clap: int = 0  # claps that wake or hide WinDive; 0 = off, the microphone stays closed
    dive: bool = True  # the wake animation
    recordable: bool = False  # let screen recorders see WinDive
    calm: bool = False  # solid panels instead of live glass
    remember: str = ""  # standing instructions, one per line (memory.py)
    live: str = "gemini-live:gemini-4-live"  # the always-listening mode's model
    consent: list[str] = field(default_factory=list)  # companies the user agreed to send to

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads((HOME / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name: type(getattr(cls(), f.name)) for f in fields(cls)}
        s = cls(**{k: v for k, v in data.items() if k in known and isinstance(v, known[k])})
        if s.mode not in ("dry-run", "drive", "guide"):
            s.mode = "dry-run"
        return s

    def patch(self, changes: dict) -> None:
        """Take changes from the interface: known names and matching types only."""
        for k, v in changes.items():
            if k in {f.name for f in fields(self)} - {"consent"} and type(v) is type(getattr(self, k)):
                setattr(self, k, v)
        if self.hotkey not in HOTKEYS:
            self.hotkey = HOTKEYS[0]
        if self.live not in LIVE_MODELS:
            self.live = next(iter(LIVE_MODELS))
        self.remember = self.remember[:2000]
        self.clap = max(0, min(2, self.clap))
        self.save()

    def save(self) -> None:
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = HOME / "settings.json.tmp"
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, HOME / "settings.json")

    # ------------------------------------------------------------------ engine
    def config(self) -> Config:
        cfg = KeyedConfig(provider=self.provider, data_dir=str(HOME / "engine"), stt_language=self.language)
        cfg.decider = self.decider()
        cfg.stt = self.stt_spec(cfg)
        # Long requests have many steps; the engine still stops when it goes in circles.
        cfg.max_turns = 40
        cfg.max_seconds = 900.0
        cfg.fps = 8.0
        cfg.risk_timeout_s = 4.0
        return cfg

    def decider(self) -> str:
        vendor = split_spec(self.provider)[0]
        return f"structured:{self.provider}" if self.second_check and vendor not in LOCAL_VENDORS else "local"

    def stt_spec(self, cfg: Config) -> str:
        if self.stt != "auto":
            return self.stt
        from freefall.audio import local_speech

        if addon.speech_spec():
            return addon.speech_spec()
        if local_speech.problem(LOCAL_SPEECH) is None:
            return LOCAL_SPEECH
        order = [split_spec(self.provider)[0], "openai", "gemini", "openrouter"]
        specs = {
            "openai": "openai:gpt-4o-mini-transcribe",
            "gemini": "gemini:gemini-3.1-flash-lite",
            "openrouter": OPENROUTER_DEFAULT,
        }
        for vendor in order:
            if vendor in specs and cfg.api_key(vendor):
                return specs[vendor]
        return LOCAL_SPEECH

    # ----------------------------------------------------------------- consent
    def receivers(self, cfg: Config | None = None) -> dict[str, list[str]]:
        """Company -> what it gets. Empty when everything stays on this PC."""
        cfg = cfg or self.config()
        out: dict[str, list[str]] = {}
        vendor = split_spec(self.provider)[0]
        if vendor not in LOCAL_VENDORS:
            out[vendor] = ["screenshots of the display you are working on", "your request", "names of on-screen controls", "what you asked it to remember"]
        heard = split_spec(cfg.stt)[0]
        if cfg.stt != "auto" and heard in COMPANIES:
            out.setdefault(heard, []).append("your voice while you hold the talk key")
        return out

    @property
    def live_vendor(self) -> str:
        return {"gemini-live": "gemini", "openai-realtime": "openai"}[split_spec(self.live)[0]]

    @property
    def live_agreed(self) -> bool:
        return f"live:{self.live_vendor}" in self.consent

    def needs_consent(self) -> list[str]:
        return [v for v in self.receivers() if v not in self.consent]


class KeyedConfig(Config):
    """The engine's config, reading saved keys first. Keys are not put in the
    environment: apps WinDive opens would inherit them."""

    def api_key(self, vendor: str) -> str | None:
        return saved_key(vendor) or super().api_key(vendor)


_keys: dict[str, str] = {}


def _target(vendor: str) -> str:
    return f"WinDive/{vendor}"


def saved_key(vendor: str) -> str | None:
    if vendor not in _keys:
        try:
            import win32cred

            blob = win32cred.CredRead(_target(vendor), win32cred.CRED_TYPE_GENERIC)["CredentialBlob"]
            _keys[vendor] = blob.decode("utf-16-le")
        except Exception:
            _keys[vendor] = ""
    return _keys[vendor] or None


def save_key(vendor: str, key: str) -> None:
    """Store a key, or forget it when `key` is empty."""
    import win32cred

    _keys.pop(vendor, None)
    if key:
        win32cred.CredWrite(
            {
                "Type": win32cred.CRED_TYPE_GENERIC,
                "TargetName": _target(vendor),
                "UserName": vendor,
                "CredentialBlob": key,
                "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            },
            0,
        )
    else:
        try:
            win32cred.CredDelete(_target(vendor), win32cred.CRED_TYPE_GENERIC, 0)
        except Exception:
            pass


def key_source(vendor: str) -> str:
    """Where this vendor's key comes from, in words. Never the key itself."""
    if vendor in LOCAL_VENDORS or addon.is_plan(vendor + ":"):
        return "No key needed"
    if saved_key(vendor):
        return "Saved in Windows Credential Manager"
    for env in DEFAULT_KEY_ENVS.get(vendor, []):
        if os.environ.get(env):
            return f"Using {env} from your environment"
    return "No key yet"

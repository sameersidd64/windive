"""Optional `windive_local` module: one more model provider, for this PC only.

It offers VENDOR, COMPANY, CHOICES, create(model), warm(model) and close(), and may
offer SPEECH with speech(language).
Without the module, nothing changes.
"""

from __future__ import annotations

import sys
from pathlib import Path

from freefall.config import Config, split_spec
from freefall.providers import get_provider

from . import ROOT, chatgpt

if (ROOT / "local").is_dir():
    sys.path.insert(0, str(ROOT / "local"))
try:
    import windive_local as extra
except ImportError:
    extra = None


def is_extra(spec: str) -> bool:
    return extra is not None and split_spec(spec)[0] == extra.VENDOR


def is_plan(spec: str) -> bool:
    """A subscription through its own signed-in program: there is no key to ask for."""
    return is_extra(spec) or split_spec(spec)[0] == chatgpt.VENDOR


def provider(spec: str, cfg: Config):
    vendor, model = split_spec(spec)
    if is_extra(spec):
        return extra.create(model)
    if vendor == chatgpt.VENDOR:
        return chatgpt.create(model, Path(cfg.data_dir).parent)
    return get_provider(spec, cfg)


async def warm(spec: str, cfg: Config) -> None:
    """Start a subscription's program while the user is still talking."""
    if is_extra(spec):
        await extra.warm(split_spec(spec)[1])
    elif is_plan(spec):
        await provider(spec, cfg).warm()


async def close() -> None:
    if extra:
        extra.close()
    await chatgpt.close()


def speech_spec() -> str:
    """Speech to text the add-on brings, or ""."""
    return getattr(extra, "SPEECH", "") if extra else ""


def choices(chatgpt_models: list[dict] = ()) -> list[dict]:
    """Plans that need no key, for the top of the model list."""
    mine = list(extra.CHOICES) if extra else []
    start = {"spec": f"{chatgpt.VENDOR}:default", "name": "ChatGPT"}
    start["note"] = chatgpt.NOTE if chatgpt.installed() else "your ChatGPT plan, needs Codex installed"
    return mine + (list(chatgpt_models) or [start])

"""Optional `windive_local` module: one more model provider, for this PC only.

It offers VENDOR, COMPANY, CHOICES, create(model), warm(model) and close(), and may
offer SPEECH with speech(language).
Without the module, nothing changes.
"""

from __future__ import annotations

import sys

from freefall.config import Config, split_spec
from freefall.providers import get_provider

from . import ROOT

if (ROOT / "local").is_dir():
    sys.path.insert(0, str(ROOT / "local"))
try:
    import windive_local as extra
except ImportError:
    extra = None


def is_extra(spec: str) -> bool:
    return extra is not None and split_spec(spec)[0] == extra.VENDOR


def provider(spec: str, cfg: Config):
    return extra.create(split_spec(spec)[1]) if is_extra(spec) else get_provider(spec, cfg)


def speech_spec() -> str:
    """Speech to text the add-on brings, or ""."""
    return getattr(extra, "SPEECH", "") if extra else ""


def choices() -> list[dict]:
    return list(extra.CHOICES) if extra else []

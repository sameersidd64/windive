"""OpenRouter's public model list, reduced to the models that can see a screen.

A plain GET without a key. Cached for a day in WinDive's folder.
"""

from __future__ import annotations

import json
import time

import httpx

from .settings import HOME

URL = "https://openrouter.ai/api/v1/models"
DAY = 24 * 3600
# Shown first: fast enough to feel live, and they point at pixels well.
PICKS = [
    "google/gemini-3.1-flash-lite",
    "google/gemini-3.8-flash",
    "anthropic/claude-haiku-5.5",
    "openai/gpt-6-luna",
    "qwen/qwen3-vl-30b-a3b-instruct",
    "qwen/qwen3-vl-8b-instruct",
]


def parse(body: dict) -> list[dict]:
    out = []
    for m in body.get("data") or []:
        arch, price = m.get("architecture") or {}, m.get("pricing") or {}
        ident = str(m.get("id") or "")
        if "image" not in (arch.get("input_modalities") or []) or (arch.get("output_modalities") or ["text"]) != ["text"]:
            continue
        if ident.endswith(":batch") or ident.startswith(("openrouter/", "~")):
            continue  # batch models answer hours later; routers pick a model of their own
        try:
            cost_in, cost_out = float(price.get("prompt") or 0) * 1e6, float(price.get("completion") or 0) * 1e6
        except ValueError:
            continue
        if cost_in < 0 or cost_out < 0:
            continue
        maker, _, name = str(m.get("name") or ident).partition(": ")
        out.append(
            {
                "id": ident,
                "name": name or maker,
                "maker": maker if name else ident.split("/")[0],
                "in": round(cost_in, 3),
                "out": round(cost_out, 3),
                "open": bool(m.get("hugging_face_id")),
                "free": cost_in == 0 and cost_out == 0,
                "pick": ident in PICKS,
            }
        )
    rank = {p: i for i, p in enumerate(PICKS)}
    return sorted(out, key=lambda m: (rank.get(m["id"], 99), m["maker"].lower(), m["name"].lower()))


def load(refresh: bool = False) -> list[dict]:
    path = HOME / "models.json"
    cached = None
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if not refresh and time.time() - cached["at"] < DAY:
            return cached["models"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        r = httpx.get(URL, timeout=15, headers={"user-agent": "windive"}, trust_env=False)
        r.raise_for_status()
        models = parse(r.json())
    except Exception:
        if cached:
            return cached["models"]
        raise
    HOME.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": time.time(), "models": models}), encoding="utf-8")
    return models

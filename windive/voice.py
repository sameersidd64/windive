"""Push to talk, speech to text through OpenRouter, and spoken replies."""

from __future__ import annotations

import asyncio
import base64
import queue
import threading
import time

import httpx
from freefall.audio.stt import MissingSTTKey, language_name, make_stt, normalize_language, pcm_to_wav
from freefall.audio.vad import rms_dbfs
from freefall.config import split_spec
from freefall.providers._http import post_json

from . import addon

RATE = 16000
MAX_SECONDS = 60


async def steady_post(url: str, **kwargs) -> dict:
    """post_json, asked again when the connection never opened (nothing was sent)."""
    for wait in (0.3, 1.0, None):
        try:
            return await post_json(url, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if wait is None:
                raise
            await asyncio.sleep(wait)
    raise AssertionError


class OpenRouterTranscription:
    """Speech to text with any audio-capable model on OpenRouter, so one key is enough."""

    PROMPT = "Transcribe this audio verbatim. Return only the spoken words, or an empty reply if there is no speech."

    def __init__(self, model: str, key: str | None, base_url: str, language: str = "") -> None:
        self.model, self.key, self.base_url = model, key, base_url
        self.language = normalize_language(language)
        self.name = f"openrouter:{model}"

    @property
    def key_missing(self) -> bool:
        return not self.key

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        if not self.key:
            raise MissingSTTKey(self.name)
        prompt = self.PROMPT
        if self.language:
            prompt = f"The speaker uses {language_name(self.language)}. {prompt}"
        audio = base64.b64encode(pcm_to_wav(pcm, rate)).decode("ascii")
        body = await steady_post(
            f"{self.base_url}/chat/completions",
            headers={"authorization": f"Bearer {self.key}"},
            payload={
                "model": self.model,
                "temperature": 0,
                "max_tokens": 400,
                "reasoning": {"enabled": False},
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "input_audio", "input_audio": {"data": audio, "format": "wav"}},
                        ],
                    }
                ],
            },
            base_url=self.base_url,
            timeout=30.0,
        )
        content = ((body.get("choices") or [{}])[0].get("message") or {}).get("content")
        return content.strip() if isinstance(content, str) else ""


def speech_to_text(spec: str, cfg):
    if spec and spec == addon.speech_spec():
        return addon.extra.speech(normalize_language(cfg.stt_language))
    vendor, model = split_spec(spec)
    if vendor == "openrouter":
        return OpenRouterTranscription(model, cfg.api_key(vendor), cfg.base_url(vendor), cfg.stt_language)
    return make_stt(spec, cfg)


def voice_stays_here(spec: str) -> bool:
    """True when the recording never leaves the PC, so it can be written down
    more than once without sending or paying anything twice."""
    from freefall.audio.local_speech import is_local

    return bool(spec) and (spec == addon.speech_spec() or is_local(spec))


class Recorder:
    """Records only between start() and stop()."""

    def __init__(self, on_level=lambda level: None, on_chunk=lambda chunk: None) -> None:
        self.on_level, self.on_chunk = on_level, on_chunk
        self._stream = None
        self._chunks: list[bytes] = []
        self._size = 0

    def start(self) -> None:
        import sounddevice as sd

        self._chunks, self._size = [], 0

        def heard(data, frames, when, status) -> None:
            if self._size < RATE * 2 * MAX_SECONDS:
                chunk = bytes(data)
                self._chunks.append(chunk)
                self._size += len(chunk)
                self.on_chunk(chunk)
                self.on_level(max(0.0, min(1.0, (rms_dbfs(chunk) + 60) / 45)))

        self._stream = sd.RawInputStream(
            samplerate=RATE, channels=1, dtype="int16", blocksize=RATE // 20, callback=heard
        )
        self._stream.start()

    def stop(self) -> bytes:
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.stop()
            stream.close()
        return self.so_far()

    def so_far(self) -> bytes:
        return b"".join(self._chunks)


class Speaker:
    """Windows' own voice: no key, no network."""

    ASYNC_PURGE = 3

    def __init__(self) -> None:
        self._q: queue.Queue[str] = queue.Queue()
        self._thread: threading.Thread | None = None

    def say(self, text: str) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="windive-voice", daemon=True)
            self._thread.start()
        self._q.put(text)

    def stop(self) -> None:
        if self._thread is not None:
            self._q.put("")

    def _run(self) -> None:
        import sys

        sys.coinit_flags = 0
        try:
            import comtypes
            import comtypes.client

            comtypes.CoInitializeEx(0)
            voice = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)
        except Exception:
            return
        while True:
            text = self._q.get()
            try:
                voice.Speak(text, self.ASYNC_PURGE if not text else 1)
            except Exception:
                time.sleep(0.1)


class ClapDetector:
    """Finds claps in 10 ms blocks: a sudden, bright burst that is gone again
    within a tenth of a second. Speech rises and falls far more slowly."""

    BLOCK = RATE // 100
    JUMP = 7.0  # times the level just before
    FLOOR = 0.045  # of full scale
    GAP = (0.12, 0.8)  # seconds between two claps

    def __init__(self, needed: int) -> None:
        self.needed = needed
        self.t = 0.0
        self.recent: list[float] = [0.0] * 6
        self.noise = 0.004
        self.burst: tuple[float, float] | None = None  # (time, loudness) waiting to be judged
        self.claps: list[float] = []

    def feed(self, block) -> bool:
        """One block of float samples in -1..1. True when the clap (or pair) is complete."""
        import numpy as np

        self.t += len(block) / RATE
        level = float(np.sqrt(np.mean(block**2)) + 1e-9)
        bright = float(np.mean(np.abs(np.diff(np.signbit(block).astype(np.int8)))))
        before = max(self.noise, sum(self.recent[-4:]) / 4)
        fired = False
        if self.burst is None:
            if level > self.FLOOR and level > self.JUMP * before and bright > 0.12:
                self.burst = (self.t, level)
        else:
            at, peak = self.burst
            peak = max(peak, level) if self.t - at < 0.02 else peak
            self.burst = (at, peak)
            if self.t - at >= 0.11:
                self.burst = None
                if level < 0.22 * peak:
                    self.claps = [c for c in self.claps if self.GAP[0] < at - c < self.GAP[1]] + [at]
        if self.claps and self.burst is None:
            if len(self.claps) >= 2 and self.needed == 2:
                fired = True
            # One clap counts only once nothing follows it: not applause.
            elif self.needed == 1 and self.t - self.claps[-1] > 0.35:
                fired = len(self.claps) == 1
                if not fired:
                    self.claps.clear()
            elif self.t - self.claps[-1] > self.GAP[1]:
                self.claps.clear()
        if fired:
            self.claps.clear()
        self.recent = [*self.recent[1:], level]
        if level < 3 * self.noise:
            self.noise = max(0.0015, 0.98 * self.noise + 0.02 * level)
        else:
            self.noise = min(0.02, self.noise * 1.002)
        return fired


class ClapListener:
    """Opt-in: keeps the microphone open, in memory only, and looks for claps."""

    def __init__(self, needed: int, clapped) -> None:
        self.needed, self.clapped = needed, clapped
        self.paused = False
        self.error: str | None = None
        self._stream = None

    def start(self) -> "ClapListener":
        import numpy as np
        import sounddevice as sd

        detector = ClapDetector(self.needed)

        def heard(data, frames, when, status) -> None:
            if self.paused:
                return
            samples = np.frombuffer(bytes(data), dtype=np.int16).astype(np.float32) / 32768
            for i in range(0, len(samples), ClapDetector.BLOCK):
                if detector.feed(samples[i : i + ClapDetector.BLOCK]):
                    self.clapped()

        try:
            self._stream = sd.RawInputStream(
                samplerate=RATE, channels=1, dtype="int16", blocksize=ClapDetector.BLOCK * 2, callback=heard
            )
            self._stream.start()
        except Exception as exc:
            self.error = f"Clap to wake needs a microphone: {exc}"
        return self

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None

"""One global shortcut: hold it to talk, tap it to type."""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from . import win

MODS = {"alt": (0x1, 0x12), "ctrl": (0x2, 0x11), "shift": (0x4, 0x10)}
KEYS = {"space": 0x20} | {f"f{i}": 0x6F + i for i in range(1, 13)} | {c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz"}
NOREPEAT, WM_HOTKEY, WM_QUIT = 0x4000, 0x0312, 0x0012
TAP_S = 0.28


def parse(text: str) -> tuple[int, int, list[int]]:
    """"Ctrl+Space" -> (modifier flags, key, every virtual key that must stay down)."""
    flags, held = 0, []
    *mods, key = [p.strip().lower() for p in text.split("+")]
    for m in mods:
        flags |= MODS[m][0]
        held.append(MODS[m][1])
    return flags, KEYS[key], [*held, KEYS[key]]


class Hotkey:
    """Calls back on its own thread: pressed() at once, then held() and released(), or tapped()."""

    def __init__(self, text: str, *, pressed, held, released, tapped) -> None:
        self.text, self.pressed, self.held, self.released, self.tapped = text, pressed, held, released, tapped
        self.error: str | None = None
        self._ready = threading.Event()
        self._tid = 0
        self._thread = threading.Thread(target=self._run, name="windive-hotkey", daemon=True)

    def start(self) -> "Hotkey":
        self._thread.start()
        self._ready.wait(2)
        return self

    def stop(self) -> None:
        if self._tid:
            win.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(2)

    def _run(self) -> None:
        msg = wintypes.MSG()
        win.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._tid = win.kernel32.GetCurrentThreadId()
        flags, vk, keys = parse(self.text)
        if not win.user32.RegisterHotKey(None, 1, flags | NOREPEAT, vk):
            self.error = f"{self.text} is already used by another app. Pick another talk key in Settings."
            self._ready.set()
            return
        self._ready.set()
        try:
            while win.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self._press(keys)
        finally:
            win.user32.UnregisterHotKey(None, 1)

    def _press(self, keys: list[int]) -> None:
        start, talking = time.monotonic(), False
        self.pressed()
        while all(win.user32.GetAsyncKeyState(k) & 0x8000 for k in keys):
            if not talking and time.monotonic() - start >= TAP_S:
                talking = True
                self.held()
            time.sleep(0.012)
        (self.released if talking else self.tapped)()

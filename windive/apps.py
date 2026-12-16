"""`open "Name"`: web links, folders, apps that are running, then installed apps.

Only names from the Start menu's own app list are ever launched. A path, a
command line or a file name from the model is never run.
"""

from __future__ import annotations

import os
import re
import time

from freefall.open_links import SCHEME, link_error

from . import win

FOLDERS = {
    "downloads": "shell:Downloads",
    "documents": "shell:Personal",
    "my documents": "shell:Personal",
    "desktop": "shell:Desktop",
    "pictures": "shell:My Pictures",
    "music": "shell:My Music",
    "videos": "shell:My Video",
    "home": "shell:UsersFilesFolder",
    "recycle bin": "shell:RecycleBinFolder",
    "this pc": "shell:MyComputerFolder",
}
ALIASES = {
    "explorer": "file explorer",
    "files": "file explorer",
    "browser": "microsoft edge",
    "vscode": "visual studio code",
    "vs code": "visual studio code",
    "word": "word",
    "calc": "calculator",
    "terminal": "terminal",
    "windows settings": "settings",
}
_UNWANTED = re.compile(r"\b(uninstall|uninstaller|remove|readme|release notes|help|website)\b", re.I)
_CACHE_S = 300


class OpenError(RuntimeError):
    pass


def normal(name: str) -> str:
    n = " ".join(re.sub(r"[^\w+#.&-]+", " ", name.lower()).split())
    return n.removesuffix(".exe").removesuffix(" app").strip()


def score(wanted: str, name: str) -> int:
    """How well an app's name answers the request; 0 is no match."""
    w, n = normal(wanted), normal(name)
    if not w or not n:
        return 0
    if w == n:
        return 100
    words, have = w.split(), n.split()
    if n.endswith(" " + w) or n.startswith(w + " "):
        return 80 - len(have)
    if all(x in have for x in words):
        return 60 - len(have)
    if len(w) >= 4 and any(h.startswith(w) for h in have):
        return 40 - len(have)
    return 0


def best(wanted: str, names: list[str]) -> int | None:
    """Index of the best match, None when nothing fits."""
    ranked = [
        (score(wanted, n), -i)
        for i, n in enumerate(names)
        if not _UNWANTED.search(n) or _UNWANTED.search(wanted)
    ]
    top = max(ranked, default=(0, 0))
    return -top[1] if top[0] > 0 else None


class Apps:
    """Runs on the UI Automation worker thread (COM is initialized there)."""

    def __init__(self) -> None:
        self._list: list[tuple[str, str]] = []
        self._at = 0.0

    def installed(self) -> list[tuple[str, str]]:
        if not self._list or time.monotonic() - self._at > _CACHE_S:
            import comtypes.client

            shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
            items = shell.NameSpace("shell:AppsFolder").Items()
            self._list = [(i.Name, i.Path) for i in (items.Item(k) for k in range(items.Count)) if i is not None]
            self._at = time.monotonic()
        return self._list

    def open(self, request: str) -> str:
        """Open or switch to `request`. Returns the name of what is now in front."""
        name = request.strip()
        if SCHEME.match(name):
            if error := link_error(name):
                raise OpenError(error)
            before = win.foreground()
            os.startfile(name)
            return self._settle(before, None) or name
        wanted = ALIASES.get(normal(name), name)
        if folder := FOLDERS.get(normal(name)):
            before = win.foreground()
            os.startfile(folder)
            return self._settle(before, None) or name
        windows = win.top_windows()
        names = [win.app_name(h) for h in windows]
        i = best(wanted, names)
        if i is not None and score(wanted, names[i]) >= 60:
            if win.activate(windows[i]):
                return win.app_name(windows[i])
        apps = self.installed()
        k = best(wanted, [n for n, _ in apps])
        if k is None:
            if i is not None and win.activate(windows[i]):
                return win.app_name(windows[i])
            raise OpenError(f'no app or folder called "{name}" was found')
        found, app_id = apps[k]
        before = win.foreground()
        os.startfile("shell:AppsFolder\\" + app_id)
        return self._settle(before, found) or found

    def _settle(self, before: int, name: str | None, timeout: float = 7.0) -> str | None:
        """Wait for the new window, and bring it forward if Windows left it behind."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            time.sleep(0.1)
            front = win.foreground()
            if front and front != before and not win.is_own(front) and win.class_name(front) not in win.SHELL_CLASSES:
                return win.app_name(front)
            if name and time.monotonic() > end - timeout + 2.0:
                for h in win.top_windows():
                    if h != before and score(name, win.app_name(h)) >= 60 and win.activate(h):
                        return win.app_name(h)
        return None

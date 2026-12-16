"""Small Win32 helpers: windows in front, app names and focus."""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from functools import lru_cache

from freefall._win32 import OUR_TAG, ensure_dpi_aware  # noqa: F401  (re-exported)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

HWND = wintypes.HWND
for name, res, args in (
    ("GetForegroundWindow", HWND, []),
    ("SetForegroundWindow", wintypes.BOOL, [HWND]),
    ("IsWindow", wintypes.BOOL, [HWND]),
    ("IsWindowVisible", wintypes.BOOL, [HWND]),
    ("IsIconic", wintypes.BOOL, [HWND]),
    ("ShowWindow", wintypes.BOOL, [HWND, ctypes.c_int]),
    ("keybd_event", None, [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]),
    ("BringWindowToTop", wintypes.BOOL, [HWND]),
    ("GetAncestor", HWND, [HWND, wintypes.UINT]),
    ("WindowFromPoint", HWND, [wintypes.POINT]),
    ("GetWindowThreadProcessId", wintypes.DWORD, [HWND, ctypes.POINTER(wintypes.DWORD)]),
    ("AttachThreadInput", wintypes.BOOL, [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]),
    ("GetWindowTextW", ctypes.c_int, [HWND, wintypes.LPWSTR, ctypes.c_int]),
    ("GetClassNameW", ctypes.c_int, [HWND, wintypes.LPWSTR, ctypes.c_int]),
    ("GetWindowRect", wintypes.BOOL, [HWND, ctypes.POINTER(wintypes.RECT)]),
    ("GetAsyncKeyState", ctypes.c_short, [ctypes.c_int]),
    ("GetWindowLongPtrW", ctypes.c_ssize_t, [HWND, ctypes.c_int]),
):
    fn = getattr(user32, name)
    fn.restype, fn.argtypes = res, args

ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [ENUMPROC, wintypes.LPARAM]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
advapi32.GetTokenInformation.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
GA_ROOT = 2
SW_RESTORE = 9
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
MODIFIER_VKS = {0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt", 0x5B: "Win", 0x5C: "Win"}
# Windows that are part of the shell itself, never an app the user is working in.
SHELL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "NotifyIconOverflowWindow"}


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


# The interface runs in another process (Electron); its windows are ours too.
OWN_PIDS = {os.getpid()} | {int(p) for p in os.environ.get("WINDIVE_UI_PID", "").split(",") if p.isdigit()}


def is_own(hwnd: int) -> bool:
    return bool(hwnd) and pid_of(hwnd) in OWN_PIDS


def own_rects(display) -> list[tuple[int, int, int, int]]:
    """Where our visible windows are on a display, without the see-through
    layer that covers all of it."""
    out: list[tuple[int, int, int, int]] = []

    def each(hwnd, _):
        if is_own(hwnd) and user32.IsWindowVisible(hwnd) and not _cloaked(hwnd):
            x0, y0, x1, y1 = window_rect(hwnd)
            if x1 - x0 > 40 and y1 - y0 > 20 and (x1 - x0) * (y1 - y0) < 0.8 * display.width_pt * display.height_pt:
                out.append((x0, y0, x1, y1))
        return True

    user32.EnumWindows(ENUMPROC(each), 0)
    return out


def idle_seconds() -> float:
    """Since the user last touched the mouse or keyboard."""

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO))
    user32.GetLastInputInfo(ctypes.byref(info))
    return ((kernel32.GetTickCount() & 0xFFFFFFFF) - info.dwTime & 0xFFFFFFFF) / 1000


def title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def exe_path(pid: int) -> str:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        return buf.value if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(h)


@lru_cache(maxsize=256)
def _exe_name(path: str) -> str:
    """The app's own name ("Google Chrome") from the program's version info."""
    try:
        import win32api

        lang, codepage = win32api.GetFileVersionInfo(path, r"\VarFileInfo\Translation")[0]
        name = win32api.GetFileVersionInfo(path, rf"\StringFileInfo\{lang:04x}{codepage:04x}\FileDescription")
        if name and name.strip():
            return name.strip()
    except Exception:
        pass
    return os.path.splitext(os.path.basename(path))[0]


def app_name(hwnd: int) -> str:
    """What a person calls the app that owns this window."""
    path = exe_path(pid_of(hwnd))
    if not path or os.path.basename(path).lower() == "applicationframehost.exe":
        return title(hwnd)  # Store apps share one host process: the title names them
    return _exe_name(path)


def is_elevated(hwnd: int) -> bool:
    """True when Windows would silently drop our input (an administrator window)."""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_of(hwnd))
    if not h:
        return True
    token = wintypes.HANDLE()
    try:
        if not advapi32.OpenProcessToken(h, 0x0008, ctypes.byref(token)):
            return ctypes.get_last_error() == 5  # access denied: a higher integrity level
        value, size = wintypes.DWORD(), wintypes.DWORD()
        ok = advapi32.GetTokenInformation(token, 20, ctypes.byref(value), 4, ctypes.byref(size))
        return bool(ok and value.value)
    finally:
        if token:
            kernel32.CloseHandle(token)
        kernel32.CloseHandle(h)


def self_elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def top_windows() -> list[int]:
    """Visible, titled app windows, front to back. Ours and the shell's are left out."""
    out: list[int] = []

    def each(hwnd, _):
        if (
            user32.IsWindowVisible(hwnd)
            and title(hwnd)
            and not is_own(hwnd)
            and class_name(hwnd) not in SHELL_CLASSES
            and not user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW
            and not _cloaked(hwnd)
        ):
            out.append(hwnd)
        return True

    user32.EnumWindows(ENUMPROC(each), 0)
    return out


def _cloaked(hwnd: int) -> bool:
    value = wintypes.DWORD()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(HWND(hwnd), 14, ctypes.byref(value), 4)
    return bool(value.value)


def popups_over(hwnd: int) -> list[int]:
    """Untitled or menu windows of the same process above `hwnd` (open menus, drop-downs)."""
    pid, out, done = pid_of(hwnd), [], False

    def each(h, _):
        nonlocal done
        if h == hwnd:
            done = True
        if done:
            return True
        if user32.IsWindowVisible(h) and pid_of(h) == pid and not _cloaked(h):
            x0, y0, x1, y1 = window_rect(h)
            if x1 - x0 > 20 and y1 - y0 > 10:
                out.append(h)
        return True

    user32.EnumWindows(ENUMPROC(each), 0)
    return out[:3]


def activate(hwnd: int, timeout: float = 1.0) -> bool:
    """Bring a window to the front and confirm that it got there."""
    if not user32.IsWindow(hwnd):
        return False
    if foreground() == hwnd:
        return True
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    if not _wait_front(hwnd, 0.15):
        # Windows lets only the app that had the last input hand the foreground
        # over. An unused key, tagged as ours, makes that us; then ask again.
        user32.keybd_event(0xE8, 0, 0, OUR_TAG)
        user32.keybd_event(0xE8, 0, 2, OUR_TAG)
        me, other = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(foreground(), None)
        attached = other and other != me and user32.AttachThreadInput(me, other, True)
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(me, other, False)
    return _wait_front(hwnd, timeout)


def _wait_front(hwnd: int, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while True:
        if foreground() == hwnd:
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.02)


def root_at(x: float, y: float) -> int:
    h = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    return (user32.GetAncestor(h, GA_ROOT) or h) if h else 0


def held_modifiers() -> list[str]:
    return sorted({n for vk, n in MODIFIER_VKS.items() if user32.GetAsyncKeyState(vk) & 0x8000})


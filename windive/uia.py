"""UI Automation: read the app in front as a numbered element table, and act on one element.

The table is the shape the engine's `elements.parse_table` expects, with the
macOS role names its safety gate knows. All COM work runs on one worker thread:
a slow or hung app can delay a read, never the planner or the UI.

A password field's value is never read and it is never typed into.
"""

from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import win

BUTTON, CHECKBOX, COMBO, EDIT, LINK = 50000, 50002, 50003, 50004, 50005
LISTITEM, MENUITEM, RADIO, SLIDER, SPINNER, TAB = 50007, 50011, 50013, 50015, 50016, 50019
TEXT, TREEITEM, DATAITEM, DOCUMENT, SPLIT = 50020, 50024, 50029, 50030, 50031
ROLES = {
    BUTTON: "AXButton",
    CHECKBOX: "AXCheckBox",
    COMBO: "AXComboBox",
    EDIT: "AXTextField",
    LINK: "AXLink",
    LISTITEM: "AXCell",
    MENUITEM: "AXMenuItem",
    RADIO: "AXRadioButton",
    SLIDER: "AXSlider",
    SPINNER: "AXIncrementor",
    TAB: "AXTab",
    TREEITEM: "AXRow",
    DATAITEM: "AXRow",
    DOCUMENT: "AXTextArea",
    SPLIT: "AXMenuButton",
}
SECURE = "AXSecureTextField"
P_RECT, P_TYPE, P_NAME, P_FOCUS, P_ENABLED, P_ID = 30001, 30003, 30005, 30008, 30010, 30011
P_HELP, P_PASSWORD, P_OFFSCREEN = 30013, 30019, 30022
CACHED = (P_RECT, P_TYPE, P_NAME, P_FOCUS, P_ENABLED, P_ID, P_HELP, P_PASSWORD)
INVOKE, VALUE, EXPAND, SELECTION_ITEM, TOGGLE = 10000, 10002, 10005, 10010, 10015
SUBTREE, DESCENDANTS = 7, 4
MAX_READ = 150
MAX_VALUES = 25  # text fields whose current text is read, per table
MULTILINE_PX = 56  # a taller edit box holds several lines
MOVED_PX = 8


@dataclass
class Seen:
    """One element as the model was shown it, to compare with before acting."""

    ref: object
    ctype: int
    name: str
    rect: tuple[int, int, int, int]
    hwnd: int
    secure: bool = False


@dataclass
class Reading:
    data: dict  # an `ax.elements` payload
    refs: dict[int, Seen]
    hwnd: int
    focus: dict | None = None
    t: float = field(default_factory=time.monotonic)


class Automation:
    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="windive-uia")
        self.error: str | None = None
        self._uia = None

    # ------------------------------------------------------------ worker thread
    def _client(self):
        if self._uia is not None:
            return self._uia
        sys.coinit_flags = 0  # multithreaded apartment: UI Automation's advice for clients
        import comtypes.client

        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U

        self.U = U
        uia = comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation2)
        uia.ConnectionTimeout = 1500
        uia.TransactionTimeout = 2500
        cond = None
        for ctype in ROLES:
            one = uia.CreatePropertyCondition(P_TYPE, ctype)
            cond = one if cond is None else uia.CreateOrCondition(cond, one)
        on_screen = uia.CreatePropertyCondition(P_OFFSCREEN, False)
        self._wanted = uia.CreateAndCondition(on_screen, cond)
        self._texts = uia.CreateAndCondition(on_screen, uia.CreatePropertyCondition(P_TYPE, TEXT))
        self._cache = uia.CreateCacheRequest()
        for p in CACHED:
            self._cache.AddProperty(p)
        self._uia = uia
        return uia

    def warm(self) -> None:
        try:
            self._client()
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"

    def _pattern(self, el, pid: int, interface: str):
        try:
            p = el.GetCurrentPattern(pid)
            return p.QueryInterface(getattr(self.U, interface)) if p else None
        except Exception:
            return None

    def _value(self, el) -> str:
        p = self._pattern(el, VALUE, "IUIAutomationValuePattern")
        try:
            return (p.CurrentValue or "")[:200] if p else ""
        except Exception:
            return ""

    def _dialog_text(self, root, hwnd: int) -> str:
        """Title and text of a message box, so the safety gate can read "Delete 3 files?"."""
        found = root.FindAllBuildCache(DESCENDANTS, self._texts, self._cache)
        parts = [win.title(hwnd)] + [found.GetElement(i).CachedName or "" for i in range(min(found.Length, 8))]
        return " ".join(p.strip() for p in parts if p.strip())[:200]

    def read(self, hwnd: int, seq: int, display, size: tuple[int, int]) -> Reading | None:
        """The elements of `hwnd` (and menus open over it), in frame pixels."""
        uia = self._client()
        width, height = size
        sx, sy = width / display.width_pt, height / display.height_pt
        rows: list[tuple[dict, Seen, bool]] = []
        focus, values, seen_at = None, 0, set()
        for h in [*win.popups_over(hwnd), hwnd]:
            try:
                root = uia.ElementFromHandle(h)
                found = root.FindAllBuildCache(DESCENDANTS, self._wanted, self._cache)
                dialog = self._dialog_text(root, h) if win.class_name(h) == "#32770" else ""
            except Exception:
                continue
            for i in range(min(found.Length, 1200)):
                el = found.GetElement(i)
                r = el.CachedBoundingRectangle
                w, hh = r.right - r.left, r.bottom - r.top
                if w < 3 or hh < 3:
                    continue
                ctype, name = el.CachedControlType, (el.CachedName or "").strip()
                editable = ctype in (EDIT, COMBO, DOCUMENT)
                secure = bool(el.CachedIsPassword)
                if not name and not editable:
                    continue
                key = (r.left, r.top, r.right, r.bottom, name)
                if key in seen_at:
                    continue
                seen_at.add(key)
                role = ROLES[ctype]
                if secure:
                    role = SECURE
                elif ctype == EDIT and hh > MULTILINE_PX:
                    role = "AXTextArea"
                row = {
                    "role": role,
                    "title": name,
                    "help": el.CachedHelpText or "",
                    "x": round((r.left - display.x) * sx),
                    "y": round((r.top - display.y) * sy),
                    "w": max(1, round(w * sx)),
                    "h": max(1, round(hh * sy)),
                }
                if not name:
                    row["id"] = el.CachedAutomationId or ""
                if not el.CachedIsEnabled:
                    row["enabled"] = False
                if dialog:
                    row["dialog"], row["layer"] = dialog, "dialog"
                elif h != hwnd:
                    row["layer"] = "menu"
                if editable and not secure and values < MAX_VALUES:
                    values += 1
                    row["value"] = self._value(el)
                if el.CachedHasKeyboardFocus and ctype != DOCUMENT:
                    focus = row
                rows.append((row, Seen(el, ctype, name, key[:4], h, secure), row.get("enabled", True)))
        # Enabled elements first when the list is too long to send whole.
        if len(rows) > MAX_READ:
            rows.sort(key=lambda r: not r[2])
        refs = {}
        for n, (row, seen, _) in enumerate(rows[:MAX_READ], 1):
            row["n"] = n
            refs[n] = seen
        data = {
            "table": f"{hwnd:x}-{seq}-{time.monotonic_ns() & 0xFFFFFF:x}",
            "frame_seq": seq,
            "frame": [width, height],
            "elements": [r[0] for r in rows[:MAX_READ]],
            "truncated": len(rows) > MAX_READ,
        }
        return Reading(data, refs, hwnd, focus)

    def _same(self, seen: Seen) -> bool:
        """Is this still the element the model was shown, in the same place?"""
        try:
            r = seen.ref.CurrentBoundingRectangle
            now = (r.left, r.top, r.right, r.bottom)
            return (
                seen.ref.CurrentControlType == seen.ctype
                and (seen.ref.CurrentName or "").strip() == seen.name
                and bool(seen.ref.CurrentIsEnabled)
                and all(abs(a - b) <= MOVED_PX for a, b in zip(now, seen.rect))
            )
        except Exception:
            return False

    def _focus(self, el) -> bool:
        try:
            el.SetFocus()
        except Exception:
            return False
        for _ in range(8):
            try:
                if el.CurrentHasKeyboardFocus:
                    return True
            except Exception:
                return False
            time.sleep(0.02)
        return False

    def act(self, seen: Seen, kind: str) -> str:
        """Press or focus an element. "ok", "click" (press it with the mouse
        instead), "focus_failed", "secure" or "stale_target"."""
        self._client()
        for wait in (0.15, 0.35, 0):  # a busy app answers late: ask again before giving up
            if self._same(seen):
                break
            time.sleep(wait)
        else:
            return "stale_target"
        if seen.secure and kind != "el_press":
            return "secure"
        editable = seen.ctype in (EDIT, DOCUMENT) or (seen.ctype == COMBO and kind != "el_press")
        if editable or kind != "el_press":
            return "ok" if self._focus(seen.ref) else "focus_failed"
        tries = {
            BUTTON: (INVOKE, TOGGLE, EXPAND),
            LINK: (INVOKE,),
            MENUITEM: (INVOKE, EXPAND, TOGGLE),
            CHECKBOX: (TOGGLE,),
            RADIO: (SELECTION_ITEM,),
            TAB: (SELECTION_ITEM,),
            SPLIT: (INVOKE,),
            COMBO: (EXPAND,),
        }.get(seen.ctype, ())
        for pid in tries:
            if pid == INVOKE:
                p, call = self._pattern(seen.ref, pid, "IUIAutomationInvokePattern"), "Invoke"
            elif pid == TOGGLE:
                p, call = self._pattern(seen.ref, pid, "IUIAutomationTogglePattern"), "Toggle"
            elif pid == SELECTION_ITEM:
                p, call = self._pattern(seen.ref, pid, "IUIAutomationSelectionItemPattern"), "Select"
            else:
                p = self._pattern(seen.ref, pid, "IUIAutomationExpandCollapsePattern")
                call = "Collapse" if p and p.CurrentExpandCollapseState == 1 else "Expand"
            if p is None:
                continue
            try:
                getattr(p, call)()
            except Exception:
                # The call reached the app: a button that opens a modal dialog
                # only returns when the dialog closes, so a timeout is a press.
                # Pressing again some other way could press it twice.
                # The next screenshot shows the model what happened.
                pass
            return "ok"
        return "click"

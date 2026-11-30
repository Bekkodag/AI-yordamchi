"""macOS: oynalar, interfeys elementlari, klaviatura (Windows'dagi tools/windows.py bilan bir xil vositalar).

Oyna ``id`` si — Quartz oyna raqami (kCGWindowNumber); topilmasa barqaror sun'iy raqam. Elementlar
Accessibility daraxtidan olinadi; turlari Windows nomlarida qaytadi (Button, Edit, MenuItem, ListItem ...),
shuning uchun tizim ko'rsatmasi va panel ikkala OS'da bir xil.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Annotated, Literal

import psutil

from .. import _fuzzy
from .._text import COMBO, PASS_NAME, PASSWORD_NOTE, SEARCH_FIELD, SEND_KEYS, clean_title
from ..base import Risk, ToolError, registry
from . import _ax
from . import _input

_clean_title = clean_title


@dataclass
class Win:
    hwnd: int
    title: str
    process: str
    pid: int
    minimized: bool
    ax: object = field(default=None, compare=False, repr=False)

    def brief(self) -> dict:
        d = {"id": self.hwnd, "title": self.title[:90], "process": self.process}
        if self.minimized:
            d["minimized"] = True
        return d


_LAST: dict[int, Win] = {}
_OK_SUBROLES = {"AXStandardWindow", "AXDialog", "AXSystemDialog", "AXFloatingWindow", ""}


def _proc_name(pid: int) -> str:
    try:
        from AppKit import NSRunningApplication

        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is not None and app.localizedName():
            return str(app.localizedName())
    except Exception:  # noqa: BLE001
        pass
    try:
        return psutil.Process(pid).name()
    except (psutil.Error, OSError):
        return "?"


def _cg_windows() -> list[dict]:
    """Ekrandagi oynalar oldindan orqaga tartibda: pid, raqam, chegara."""
    import Quartz

    opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    out = []
    for d in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:
        if d.get("kCGWindowLayer", 1) != 0:
            continue
        b = d.get("kCGWindowBounds") or {}
        out.append({"pid": int(d.get("kCGWindowOwnerPID", 0)), "num": int(d.get("kCGWindowNumber", 0)),
                    "bounds": (float(b.get("X", 0)), float(b.get("Y", 0)), float(b.get("Width", 0)),
                               float(b.get("Height", 0)))})
    return out


def _match_cg(pid: int, fr, cg: list[dict], used: set[int]) -> tuple[int, int]:
    """(oyna raqami, z-tartib) — pid va chegara bo'yicha. Topilmasa (0, katta son)."""
    if fr:
        for i, c in enumerate(cg):
            if c["pid"] == pid and c["num"] not in used and all(abs(a - b) < 3 for a, b in zip(c["bounds"], fr)):
                return c["num"], i
    return 0, 10_000


def list_top_windows() -> list[Win]:
    """Ilova oynalari, eng oldingisi birinchi (yig'ilganlar oxirida)."""
    from AppKit import NSWorkspace

    _ax.require()
    ws = NSWorkspace.sharedWorkspace()
    cg = _cg_windows()
    me = os.getpid()
    rows: list[tuple[int, Win]] = []
    used: set[int] = set()
    for app in ws.runningApplications():
        try:
            if app.activationPolicy() != 0 or app.isTerminated():  # 0 = oddiy (Dock'dagi) ilova
                continue
            pid = int(app.processIdentifier())
        except Exception:  # noqa: BLE001
            continue
        if pid == me:
            continue
        name = str(app.localizedName() or "?")
        axapp = _ax.app_element(pid)
        for i, w in enumerate(_ax.attr(axapp, "AXWindows") or []):
            if _ax.text(_ax.attr(w, "AXSubrole")) not in _OK_SUBROLES:
                continue
            fr = _ax.frame(w)
            minimized = bool(_ax.attr(w, "AXMinimized"))
            num, z = _match_cg(pid, fr, cg, used)
            if num:
                used.add(num)
            else:
                num = 9_000_000 + (pid % 90_000) * 10 + min(i, 9)
                z = 20_000 if minimized else 10_000
            title = _ax.text(_ax.attr(w, "AXTitle")) or name
            rows.append((z, Win(num, title, name, pid, minimized, w)))
    rows.sort(key=lambda r: r[0])
    wins = [w for _, w in rows]
    _LAST.clear()
    _LAST.update({w.hwnd: w for w in wins})
    return wins


def _by_id(hwnd: int) -> Win | None:
    w = _LAST.get(hwnd)
    if w is None:
        w = next((x for x in list_top_windows() if x.hwnd == hwnd), None)
    return w


def _keys(w: Win) -> list[str]:
    title = _clean_title(w.title)
    parts = [p.strip() for p in title.replace(" — ", " - ").split(" - ") if p.strip()]
    return [w.title, title, w.process, *(parts[-1:] or [])]


def find_windows(query: str) -> list[Win]:
    wins = list_top_windows()
    q = query.strip()
    if q.isdigit():
        return [w for w in wins if w.hwnd == int(q)]
    return [w for _, w in _fuzzy.rank(q, wins, _keys, threshold=0.6)]


def _front() -> Win | None:
    from AppKit import NSWorkspace

    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return None
    pid = int(app.processIdentifier())
    fw = _ax.attr(_ax.app_element(pid), "AXFocusedWindow")
    wins = [w for w in list_top_windows() if w.pid == pid]
    if fw is not None:
        fr, title = _ax.frame(fw), _ax.text(_ax.attr(fw, "AXTitle"))
        for w in wins:
            if _ax.frame(w.ax) == fr and (w.title == title or not title):
                return w
    if wins:
        return wins[0]
    name = str(app.localizedName() or "?")
    return Win(0, name, name, pid, False, None)


def resolve_window(query: str | None) -> Win:
    if not query:
        w = _front()
        if w is None:
            raise ToolError("No foreground window")
        return w
    found = find_windows(query)
    if not found:
        raise ToolError(f"No window matches '{query}'. Use list_windows to see open windows.")
    return found[0]


def foreground_brief() -> dict:
    try:
        return resolve_window(None).brief()
    except ToolError:
        return {}


def window_rect(w: Win) -> tuple[int, int, int, int]:
    fr = _ax.frame(w.ax) if w.ax is not None else None
    if not fr:
        raise ToolError("Cannot read the window position")
    x, y, ww, hh = fr
    return int(x), int(y), int(x + ww), int(y + hh)


def _activate(pid: int) -> None:
    from AppKit import NSRunningApplication

    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is not None:
        app.activateWithOptions_(1 << 1)  # NSApplicationActivateIgnoringOtherApps


def _front_pid() -> int:
    from AppKit import NSWorkspace

    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return int(app.processIdentifier()) if app is not None else 0


def bring_to_front(hwnd: int) -> bool:
    w = _by_id(hwnd)
    if w is None:
        return False
    if w.ax is not None and w.minimized:
        _ax.set_attr(w.ax, "AXMinimized", False)
    _activate(w.pid)
    if w.ax is not None:
        _ax.perform(w.ax, "AXRaise")
        _ax.set_attr(w.ax, "AXMain", True)
    deadline = time.time() + 1.5
    while time.time() < deadline:
        if _front_pid() == w.pid:
            return True
        time.sleep(0.1)
    try:  # zaxira: AppleScript orqali faollashtirish
        from ...osinfo import as_str, osascript

        osascript(f"tell application id {as_str(_bundle_id(w.pid))} to activate", timeout=5)
        time.sleep(0.3)
    except Exception:  # noqa: BLE001
        pass
    return _front_pid() == w.pid


def _bundle_id(pid: int) -> str:
    from AppKit import NSRunningApplication

    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    return str(app.bundleIdentifier() or "") if app is not None else ""


# --------------------------------------------------------------------------- parol so'raydigan joylar

def is_password_control(el) -> bool:
    try:
        role, sub = _ax.text(_ax.attr(el, "AXRole")), _ax.text(_ax.attr(el, "AXSubrole"))
        if sub == "AXSecureTextField":
            return True
        if role not in ("AXTextField", "AXTextArea", "AXComboBox"):
            return False
        return bool(PASS_NAME.search(_ax.name_of(el)))
    except Exception:  # noqa: BLE001
        return False


def password_prompt(hwnd: int, budget_s: float = 1.2) -> dict | None:
    w = _by_id(hwnd)
    if w is None or w.ax is None:
        return None
    if PASS_NAME.search(w.title or ""):
        return {"window_title": w.title, "field": w.title}
    t0, stack, seen = time.time(), [(w.ax, 0)], 0
    while stack and seen < 600 and time.time() - t0 < budget_s:
        el, d = stack.pop()
        seen += 1
        if d and is_password_control(el):
            return {"window_title": w.title, "field": _ax.name_of(el)[:60] or "password"}
        if d < 14:
            stack.extend((k, d + 1) for k in _ax.children(el))
    return None


def focused_is_password() -> bool:
    el = _ax.focused_element()
    return el is not None and is_password_control(el)


# --------------------------------------------------------------------------- window tools

@registry.tool()
def list_windows() -> dict:
    """List open application windows (id, title, process). The first one marked active is in front."""
    wins = list_top_windows()
    fg = _front()
    return {"active_id": fg.hwnd if fg else 0, "windows": [w.brief() for w in wins[:40]], "count": len(wins)}


@registry.tool()
def focus_window(query: Annotated[str, "Window title, app name or window id"]) -> dict:
    """Bring a window to the front (restores it if minimized)."""
    w = resolve_window(query)
    ok = bring_to_front(w.hwnd)
    res = {"ok": ok, "window": w.brief(), "verified_foreground": ok}
    pp = password_prompt(w.hwnd)
    if pp:
        res["password_prompt"] = {**pp, "note": PASSWORD_NOTE}
    return res


def _visible_frame() -> tuple[float, float, float, float]:
    """Asosiy ekranning ishchi maydoni (menyu satri va Dock'siz), yuqori-chap koordinatalarda."""
    from AppKit import NSScreen

    scr = NSScreen.mainScreen()
    full, vf = scr.frame(), scr.visibleFrame()
    top = full.size.height - (vf.origin.y + vf.size.height)
    return vf.origin.x, top, vf.size.width, vf.size.height


@registry.tool()
def window_action(
    query: Annotated[str, "Window title, app name or window id"],
    action: Literal["minimize", "maximize", "restore"],
) -> dict:
    """Minimize, maximize or restore a window."""
    w = resolve_window(query)
    if w.ax is None:
        raise ToolError("This window cannot be controlled")
    if action == "minimize":
        _ax.set_attr(w.ax, "AXMinimized", True)
    else:
        _ax.set_attr(w.ax, "AXMinimized", False)
        bring_to_front(w.hwnd)
        if action == "maximize":
            _ax.set_frame(w.ax, *_visible_frame())
    time.sleep(0.3)
    state = "minimized" if _ax.attr(w.ax, "AXMinimized") else (
        "maximized" if action == "maximize" else "normal")
    return {"window": w.brief(), "state": state}


@registry.tool()
def close_window(
    query: Annotated[str, "Window title, app name or window id"],
    all_matching: Annotated[bool, "Close every matching window, not only the best match"] = False,
) -> dict:
    """Close a whole window gracefully (like clicking the red button). The app may ask 'save changes?'.
    For a browser this closes ALL its tabs - to close one tab use press_keys('cmd+w') instead."""
    found = find_windows(query)
    if not found:
        raise ToolError(f"No window matches '{query}'")
    if not all_matching and len(found) > 1 and len({w.process for w in found}) > 1:
        return {"ok": False, "ambiguous": True, "candidates": [w.brief() for w in found[:8]],
                "hint": "Several windows match. Ask the user which one, or pass the window id."}
    targets = found if all_matching else found[:1]
    for w in targets:
        btn = _ax.attr(w.ax, "AXCloseButton") if w.ax is not None else None
        if btn is None or not _ax.perform(btn, "AXPress"):
            bring_to_front(w.hwnd)
            _input.hotkey("cmd+w")
    deadline = time.time() + 4
    ids = {w.hwnd for w in targets}
    still: list[dict] = []
    while time.time() < deadline:
        cur = {w.hwnd: w for w in list_top_windows()}
        still = [cur[i].brief() for i in ids if i in cur]
        if not still:
            break
        time.sleep(0.2)
    res = {"closed": [w.brief() for w in targets if w.hwnd not in {s["id"] for s in still}], "still_open": still}
    if still:
        res["ok"] = False
        res["hint"] = "Window did not close; it may be showing a save dialog. Check with get_ui_elements."
        res["active_window"] = foreground_brief()
    return res


@registry.tool(risk=Risk.CONFIRM,
               confirm=lambda a: f"'{a.get('name')}' jarayonini majburan to'xtatish (saqlanmagan ishlar yo'qoladi)")
def kill_process(name: Annotated[str, "Process name like 'Google Chrome' or 'Telegram', or a PID"]) -> dict:
    """Force-kill a process (unsaved work is lost). Prefer close_window first."""
    n = name.lower().removesuffix(".app")
    procs = [p for p in psutil.process_iter(["pid", "name"])
             if (n.isdigit() and p.info["pid"] == int(n)) or (p.info["name"] or "").lower() == n]
    if not procs:
        raise ToolError(f"No process named '{name}'")
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    gone, alive = psutil.wait_procs(procs, timeout=3)
    return {"killed": len(gone), "still_running": len(alive)}


# --------------------------------------------------------------------------- UI elements

_ELEMENTS: dict[int, object] = {}
_ELEMENTS_WIN: dict = {}
ROLE_TYPES = {
    "AXButton": "Button", "AXMenuButton": "Button", "AXDisclosureTriangle": "Button",
    "AXTextField": "Edit", "AXTextArea": "Edit", "AXComboBox": "ComboBox", "AXPopUpButton": "ComboBox",
    "AXMenuItem": "MenuItem", "AXMenuBarItem": "MenuItem", "AXCheckBox": "CheckBox",
    "AXRadioButton": "RadioButton", "AXLink": "Hyperlink", "AXRow": "ListItem", "AXCell": "ListItem",
    "AXSlider": "Slider", "AXIncrementor": "Spinner", "AXTab": "TabItem",
}
EDIT_ROLES = {"AXTextField", "AXTextArea", "AXComboBox"}


def _row_name(el, budget: int = 12) -> str:
    """Ro'yxat qatori nomi — ichidagi birinchi matnlar."""
    out, stack = [], list(_ax.children(el))
    while stack and budget > 0 and len(out) < 3:
        c = stack.pop(0)
        budget -= 1
        t = _ax.text(_ax.attr(c, "AXValue")) if _ax.text(_ax.attr(c, "AXRole")) == "AXStaticText" else ""
        if t:
            out.append(t)
        stack.extend(_ax.children(c))
    return " · ".join(out)


def _label(el, role: str) -> str:
    name = _ax.name_of(el)
    if not name and role in ("AXRow", "AXCell"):
        name = _row_name(el)
    return name


def _walk_roots(w: Win) -> list:
    roots = [w.ax]
    # ochiq menyu (menyu satridagi tanlangan band) oyna daraxtida emas — alohida qo'shamiz
    bar = _ax.attr(_ax.app_element(w.pid), "AXMenuBar")
    if bar is not None:
        opened = [m for m in _ax.children(bar) if _ax.attr(m, "AXSelected")]
        roots += opened or [bar]
    return roots


@registry.tool(timeout=30)
def get_ui_elements(
    window: Annotated[str | None, "Window title/app/id; empty = active window"] = None,
    filter_text: Annotated[str | None, "Only elements whose name contains this text"] = None,
    max_elements: int = 60,
) -> dict:
    """Read clickable/typeable UI elements of a window (buttons, fields, menu items, list items) and the app's
    menu bar. Returns numbered elements; use the numbers with click_element / set_element_text.
    Numbers are valid only until the UI changes, so call this again after actions."""
    w = resolve_window(window)
    if window:
        bring_to_front(w.hwnd)
    if w.ax is None:
        raise ToolError("Cannot access UI of this window")
    _ELEMENTS.clear()
    _ELEMENTS_WIN.clear()
    _ELEMENTS_WIN.update(win=w, names={})
    out: list[dict] = []
    pw_fields: list[str] = []
    flt = filter_text.lower() if filter_text else None
    t0, visited = time.time(), 0
    for root in _walk_roots(w):
        stack = [(root, 0)]
        while stack and len(out) < max_elements and visited < 3000 and time.time() - t0 < 6:
            el, depth = stack.pop()
            visited += 1
            role = _ax.text(_ax.attr(el, "AXRole"))
            # yopiq menyular ichiga kirmaymiz (yuzlab band); ochilgan menyu ildiz sifatida keladi (depth 0)
            if depth < 25 and (role != "AXMenuBarItem" or depth == 0):
                stack.extend((k, depth + 1) for k in reversed(_ax.children(el)))
            if depth == 0 or role not in ROLE_TYPES:
                continue
            if _ax.attr(el, "AXEnabled") is False:
                continue
            fr = _ax.frame(el)
            if fr is not None and (fr[2] <= 0 or fr[3] <= 0):
                continue
            name = _label(el, role)
            if not name and role not in EDIT_ROLES:
                continue
            if flt and flt not in name.lower():
                continue
            idx = len(out) + 1
            _ELEMENTS[idx] = el
            _ELEMENTS_WIN["names"][idx] = name
            item = {"n": idx, "type": ROLE_TYPES[role], "name": name[:60]}
            if is_password_control(el):
                item["password"] = True
                pw_fields.append(name[:60] or "password")
            elif role in EDIT_ROLES:
                v = _ax.text(_ax.attr(el, "AXValue"))
                if v:
                    item["value"] = v[:80]
            out.append(item)
    res = {"window": w.brief(), "elements": out, "truncated": len(out) >= max_elements,
           "elapsed_ms": int((time.time() - t0) * 1000)}
    if pw_fields:
        res["password_prompt"] = {"fields": pw_fields, "note": PASSWORD_NOTE}
    return res


@registry.tool(timeout=30)
def read_window_text(
    window: Annotated[str | None, "Window title/app/id; empty = active window"] = None,
    max_chars: int = 3000,
) -> dict:
    """Read the text a window is showing (labels, results, messages, field contents).
    Use it to check what an app actually displays after an action, e.g. a calculator result."""
    w = resolve_window(window)
    if w.ax is None:
        raise ToolError("Cannot access UI of this window")
    seen: set[str] = set()
    lines: list[str] = []
    total, visited, t0 = 0, 0, time.time()
    stack = [(w.ax, 0)]
    while stack and total < max_chars and visited < 4000 and time.time() - t0 < 6:
        el, depth = stack.pop()
        visited += 1
        if depth < 25:
            stack.extend((k, depth + 1) for k in reversed(_ax.children(el)))
        role = _ax.text(_ax.attr(el, "AXRole"))
        txt = ""
        if role in ("AXStaticText", "AXHeading"):
            txt = _ax.text(_ax.attr(el, "AXValue")) or _ax.text(_ax.attr(el, "AXTitle"))
        elif role in EDIT_ROLES and not is_password_control(el):
            txt = _ax.text(_ax.attr(el, "AXValue"))
        if txt:
            txt = " ".join(txt.split())
            if txt not in seen:
                seen.add(txt)
                lines.append(txt)
                total += len(txt)
    text = "\n".join(lines)
    return {"window": w.brief(), "text": text[:max_chars], "truncated": len(text) > max_chars}


def _element(n: int):
    el = _ELEMENTS.get(n)
    if el is None:
        raise ToolError(f"Element {n} unknown. Call get_ui_elements first.")
    return el


@registry.tool(timeout=20)
def click_element(n: Annotated[int, "Element number from get_ui_elements"],
                  double: bool = False,
                  position: Annotated[Literal["center", "left", "right"],
                                      "Where to click inside the element. 'left' hits an icon at its left edge, "
                                      "e.g. the download/open icon of a file in a Telegram message"] = "center",
                  ) -> dict:
    """Click a UI element by its number from get_ui_elements."""
    el = _element(n)
    name = _ELEMENTS_WIN.get("names", {}).get(n, "")
    done = False
    if not double and position == "center":
        acts = _ax.actions(el)
        role = _ax.text(_ax.attr(el, "AXRole"))
        if "AXPress" in acts:
            done = _ax.perform(el, "AXPress")
        elif role in ("AXRow", "AXCell"):
            done = _ax.set_attr(el, "AXSelected", True)
        elif "AXPick" in acts:
            done = _ax.perform(el, "AXPick")
    if not done:
        fr = _ax.frame(el)
        if not fr or fr[2] <= 0 or fr[3] <= 0:
            raise ToolError("Element is not visible on screen; scroll to it first")
        x0, y0, ww, hh = fr
        pad = min(32, max(8, ww / 6))
        x = x0 + ww / 2 if position == "center" else (x0 + pad if position == "left" else x0 + ww - pad)
        y = y0 + min(hh / 2, 40)
        _input.click(x, y, double=double)
    time.sleep(0.5)
    _ELEMENTS.clear()
    return {"clicked": name, "active_window": foreground_brief(),
            "note": "UI may have changed; call get_ui_elements to see the new state."}


# --------------------------------------------------------------------------- xabar yuborish tasdig'i

MESSENGERS = {"telegram": "Telegram", "whatsapp": "WhatsApp", "slack": "Slack", "microsoft teams": "Teams",
              "teams": "Teams", "discord": "Discord", "viber": "Viber", "signal": "Signal", "messages": "Messages",
              "xabarlar": "Messages", "сообщения": "Messages"}


def _target(args: dict) -> Win | None:
    try:
        return resolve_window(args.get("window"))
    except ToolError:
        return None


def _messenger(args: dict) -> tuple[str, str] | None:
    w = _target(args)
    if w and w.process.lower() in MESSENGERS:
        return MESSENGERS[w.process.lower()], _clean_title(w.title)
    return None


def _types_and_sends(args: dict) -> bool:
    return bool((args.get("press_enter") or "\n" in (args.get("text") or "")) and _messenger(args))


def _keys_send(args: dict) -> bool:
    return (args.get("combo") or "").strip().lower().replace(" ", "") in SEND_KEYS and bool(_messenger(args))


def _element_sends(args: dict) -> bool:
    if not (args.get("press_enter") or "\n" in (args.get("text") or "")):
        return False
    w = _ELEMENTS_WIN.get("win")
    if not w or w.process.lower() not in MESSENGERS:
        return False
    try:
        name = (_ELEMENTS_WIN["names"].get(int(args.get("n")), "") or "").lower()
    except (TypeError, ValueError):
        name = ""
    return not any(k in name for k in SEARCH_FIELD)


def _element_confirm(args: dict) -> str:
    w = _ELEMENTS_WIN.get("win")
    app = MESSENGERS.get(w.process.lower(), "Messenger") if w else "Messenger"
    title = _clean_title(w.title) if w else "?"
    if w is not None and w.ax is not None:
        title = _clean_title(_ax.text(_ax.attr(w.ax, "AXTitle"))) or title
    return f"{app}da '{title}' ga xabar yuborish\n  Matn: {(args.get('text') or '')[:300]}"


def _send_confirm(args: dict) -> str:
    m = _messenger(args) or ("Messenger", "?")
    body = args.get("text") or "(xabar maydonidagi matn)"
    return f"{m[0]}da '{m[1]}' ga xabar yuborish\n  Matn: {body[:300]}"


@registry.tool(timeout=20, risk=Risk.CONFIRM, confirm_if=lambda a: _element_sends(a),
               confirm=lambda a: _element_confirm(a))
def set_element_text(n: Annotated[int, "Element number (an Edit field) from get_ui_elements"],
                     text: str, press_enter: bool = False) -> dict:
    """Put text into an input field (replaces its content) and optionally press Enter.
    Refuses password fields - the user types passwords themselves."""
    el = _element(n)
    if is_password_control(el):
        return {"ok": False, "password_field": True, "field": _ax.name_of(el), "error": PASSWORD_NOTE}
    _ax.set_attr(el, "AXFocused", True)
    verified = None
    if _ax.set_attr(el, "AXValue", text):
        time.sleep(0.1)
        verified = _ax.text(_ax.attr(el, "AXValue")) == text.strip()
    if not verified:
        fr = _ax.frame(el)
        if fr:
            _input.click(fr[0] + fr[2] / 2, fr[1] + fr[3] / 2)
        _input.hotkey("cmd+a")
        _input.type_text(text)
        time.sleep(0.1)
        v = _ax.attr(el, "AXValue")
        verified = None if v is None else _ax.text(v) == text.strip()
    if press_enter:
        _input.hotkey("enter")
        time.sleep(0.4)
    return {"field": _ELEMENTS_WIN.get("names", {}).get(n, ""), "verified": verified,
            "active_window": foreground_brief()}


@registry.tool(risk=Risk.CONFIRM, confirm_if=_types_and_sends, confirm=_send_confirm)
def type_text(text: Annotated[str, "Text to type into the currently focused place"],
              window: Annotated[str | None, "Focus this window first (title/app/id)"] = None,
              press_enter: bool = False) -> dict:
    """Type text with the keyboard into the active window (supports Uzbek letters).
    Not for shortcuts: use press_keys for 'cmd+n', 'enter', 'f5' etc."""
    if COMBO.match(text.strip()):
        raise ToolError(f"'{text}' looks like a keyboard shortcut; use press_keys(combo='{text.strip()}') instead")
    if window:
        w = resolve_window(window)
        if not bring_to_front(w.hwnd):
            raise ToolError(f"Could not bring '{w.title}' to front")
        time.sleep(0.2)
    if focused_is_password():
        return {"ok": False, "password_field": True, "error": PASSWORD_NOTE, "active_window": foreground_brief()}
    _input.type_text(text)
    note = None
    if press_enter and text.rstrip(" ").endswith(("=", "\n")):
        note = "Enter not pressed: text already ends with '=' / newline (would submit twice)"
    elif press_enter:
        _input.hotkey("enter")
    time.sleep(0.15)
    res = {"typed_chars": len(text), "active_window": foreground_brief()}
    if note:
        res["note"] = note
    return res


@registry.tool(risk=Risk.CONFIRM, confirm_if=_keys_send, confirm=_send_confirm)
def press_keys(combo: Annotated[str, "Key or combination, e.g. 'enter', 'cmd+s', 'cmd+tab', 'cmd+w', 'pageup'. "
                                     "Windows-style ctrl+... shortcuts are converted to cmd+..."],
               window: Annotated[str | None, "Focus this window first"] = None,
               times: int = 1) -> dict:
    """Press a keyboard key or shortcut in the active window."""
    w = None
    if window:
        w = resolve_window(window)
        bring_to_front(w.hwnd)
        time.sleep(0.2)
    app = (w or _front() or Win(0, "", "", 0, False)).process
    try:
        real = _input.mac_combo(combo, app)
        for _ in range(max(1, min(times, 50))):
            _input.hotkey(real)
            time.sleep(0.05)
    except ValueError as e:
        raise ToolError(str(e)) from e
    time.sleep(0.3)
    res = {"pressed": real, "times": times, "active_window": foreground_brief()}
    if real != combo.replace(" ", "").lower():
        res["note"] = f"'{combo}' was sent as '{real}' (macOS shortcut)"
    return res

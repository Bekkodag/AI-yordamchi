"""macOS: ilovalarni topish va ishga tushirish (/Applications va tizim ilovalari)."""

from __future__ import annotations

import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from .._fuzzy import rank
from ..base import ToolError, registry
from . import _ax
from .windows import bring_to_front, find_windows, list_top_windows, resolve_window

APP_DIRS = ["/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
            "~/Applications", "/System/Library/CoreServices/Applications"]
EXTRA_APPS = ["/System/Library/CoreServices/Finder.app"]
_SKIP_WORDS = ("uninstall", "удал", "o'chirish", "updater", "crash reporter")

# Talaffuz/STT va Windows nomlari -> macOS ilovasi
ALIASES = {
    "brauzer": "safari", "xrom": "google chrome", "chrome": "google chrome", "gugl xrom": "google chrome",
    "telegramm": "telegram", "word": "microsoft word", "vord": "microsoft word", "excel": "microsoft excel",
    "eksel": "microsoft excel", "powerpoint": "microsoft powerpoint", "kalkulyator": "calculator",
    "kalkulator": "calculator", "калькулятор": "calculator", "блокнот": "textedit", "bloknot": "textedit",
    "notepad": "textedit", "sozlamalar": "system settings", "settings": "system settings",
    "fayllar": "finder", "provodnik": "finder", "explorer": "finder", "file explorer": "finder",
    "vs code": "visual studio code", "vscode": "visual studio code", "edge": "microsoft edge",
    "klod": "claude", "clod": "claude", "клод": "claude",
}
WEBSITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "chatgpt": "https://chatgpt.com", "github": "https://github.com", "kun uz": "https://kun.uz", "kun.uz": "https://kun.uz",
    "daryo": "https://daryo.uz", "instagram": "https://www.instagram.com", "facebook": "https://www.facebook.com",
    "google maps": "https://maps.google.com", "translate": "https://translate.google.com",
}


@dataclass(frozen=True)
class App:
    name: str
    app_id: str   # .app yo'li


def scan_apps(dirs: list[str] | None = None) -> list[App]:
    found: dict[str, App] = {}

    def add(p: Path) -> None:
        name = p.stem
        if not any(w in name.lower() for w in _SKIP_WORDS):
            found.setdefault(name.lower(), App(name, str(p)))

    for d in dirs or APP_DIRS:
        base = Path(d).expanduser()
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            if p.suffix == ".app":
                add(p)
            elif p.is_dir() and not p.name.startswith("."):  # "Microsoft Office/…app" kabi papkalar
                try:
                    for q in p.iterdir():
                        if q.suffix == ".app":
                            add(q)
                except OSError:
                    continue
    for x in EXTRA_APPS:
        if Path(x).exists():
            add(Path(x))
    return list(found.values())


class AppIndex:
    def __init__(self) -> None:
        self._apps: list[App] = []
        self._loaded_at = 0.0
        self._lock = threading.Lock()

    def load(self, force: bool = False) -> list[App]:
        with self._lock:
            if self._apps and not force and time.time() - self._loaded_at < 600:
                return self._apps
            self._apps = scan_apps()
            self._loaded_at = time.time()
            return self._apps

    def search(self, query: str, limit: int = 5) -> list[tuple[float, App]]:
        q = ALIASES.get(query.strip().lower(), query)
        res = rank(q, self.load(), lambda a: [a.name], threshold=0.6)
        if not res:
            res = rank(q, self.load(force=True), lambda a: [a.name], threshold=0.6)
        return res[:limit]


index = AppIndex()


def app_popups(process: str, main_hwnd: int | None = None, settle_s: float = 0.0) -> dict:
    """Ilovaning dialog oynalari va varaqlari (sheet) — avtomatik yopilmaydi, faqat ko'rsatiladi."""
    if settle_s:
        time.sleep(settle_s)
    popups = []
    for w in list_top_windows():
        if w.process != process or w.ax is None:
            continue
        sub = _ax.text(_ax.attr(w.ax, "AXSubrole"))
        if sub in ("AXDialog", "AXSystemDialog") and w.hwnd != main_hwnd:
            popups.append({"id": w.hwnd, "title": w.title[:80]})
        for c in _ax.children(w.ax):
            if _ax.text(_ax.attr(c, "AXRole")) == "AXSheet":
                popups.append({"id": w.hwnd, "title": (_ax.name_of(c) or "sheet on " + w.title)[:80]})
    out: dict = {}
    if popups:
        out["popups"] = popups[:4]
        out["popup_hint"] = ("A dialog is open: read it with get_ui_elements on that window, then continue the "
                             "user's task. Never click buy/activate/sign-in/accept buttons; ask the user if the "
                             "dialog asks a real question.")
    return out


def _wait_new_windows(before: set[int], pid_name: str, timeout: float = 10.0) -> list:
    deadline = time.time() + timeout
    while time.time() < deadline:
        new = [w for w in list_top_windows() if w.hwnd not in before]
        if new:
            time.sleep(0.6)
            return [w for w in list_top_windows() if w.hwnd not in before]
        time.sleep(0.3)
    return [w for w in list_top_windows() if w.process.lower() == pid_name.lower()][:1]


@registry.tool(timeout=40)
def open_app(
    name: Annotated[str, "Application name, e.g. 'safari', 'telegram', 'word', 'textedit', 'calculator'"],
    new_instance: Annotated[bool, "Start a new instance even if already open"] = False,
) -> dict:
    """Open (launch) an application. If it is already open, brings its window to the front instead.
    The result tells whether a window actually appeared."""
    matches = index.search(name)
    if not matches:
        site = WEBSITES.get(name.strip().lower().removesuffix(".com"))
        if site:
            from ...osinfo import open_default

            open_default(site)
            return {"app": name, "opened_website": site, "note": "Not an installed app; opened the website."}
        raise ToolError(f"No installed application matches '{name}'. Try search_apps.")
    top_score, app = matches[0]
    ties = {a.name for s, a in matches if s >= top_score - 0.01}
    if len({t.lower() for t in ties}) > 1 and top_score < 1.0:
        return {"ok": False, "ambiguous": True, "candidates": sorted(ties)[:6],
                "hint": "Several apps match; ask the user which one, then call open_app with the exact name."}
    if not _ax.trusted():
        # Accessibility ruxsatisiz oynalarni ko'rib bo'lmaydi, lekin ishga tushirish (`open -a`) uchun
        # u kerak emas: ilovani ochamiz (ochiq bo'lsa, macOS o'zi oldinga chiqaradi) va ruxsatni eslatamiz.
        cmd = ["open", "-n", "-a", app.app_id] if new_instance else ["open", "-a", app.app_id]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            raise ToolError(f"Could not launch {app.name}: {r.stderr.strip()[:200]}")
        return {"app": app.name, "launched": True, "window_check": "skipped",
                "note": "Opened, but windows could not be checked. " + _ax.ACCESS_HINT}
    if not new_instance:
        existing = [w for w in find_windows(app.name) if w.process.lower() == app.name.lower()] or \
            find_windows(app.name)
        if existing:
            main = existing[0]
            ok = bring_to_front(main.hwnd)
            return {"app": app.name, "already_open": True, "focused": ok, "window": main.brief(),
                    **app_popups(main.process, main.hwnd)}
    before = {w.hwnd for w in list_top_windows()}
    cmd = ["open", "-n", "-a", app.app_id] if new_instance else ["open", "-a", app.app_id]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise ToolError(f"Could not launch {app.name}: {r.stderr.strip()[:200]}")
    slow = any(k in app.name.lower() for k in ("microsoft", "office", "libreoffice", "xcode"))
    new = _wait_new_windows(before, app.name, timeout=25.0 if slow else 10.0)
    if not new:
        return {"ok": False, "app": app.name, "launched": True, "window_appeared": False,
                "hint": "Launched but no window appeared yet (app may run in the menu bar or start slowly). "
                        "Check with list_windows."}
    main = new[0]
    return {"app": app.name, "launched": True, "window_appeared": True, "windows": [w.brief() for w in new[:3]],
            **app_popups(main.process, main.hwnd, settle_s=1.0)}


@registry.tool()
def search_apps(query: Annotated[str, "Part of an application name"]) -> dict:
    """Search installed applications by name (to find the exact name before open_app)."""
    return {"matches": [{"name": a.name, "score": round(s, 2)} for s, a in index.search(query, limit=10)]}


@registry.tool(timeout=30)
def close_popups(window: Annotated[str, "Window id/title/app whose blocking dialogs to list"]) -> dict:
    """List an app's open dialogs and sheets (on macOS nothing is closed automatically - read the dialog with
    get_ui_elements and decide)."""
    w = resolve_window(window)
    return {"window": w.brief(), "popups": [], **app_popups(w.process, w.hwnd)}

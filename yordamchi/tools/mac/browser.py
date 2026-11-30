"""macOS: brauzer vkladkalari — AppleScript orqali (Safari va Chromium oilasi: Chrome, Edge, Brave, Arc...).

Windows'dagi UIAutomation'dan ishonchliroq: brauzer vkladka sarlavhasi va URL'ini o'zi beradi.
Birinchi marta macOS "… ni boshqarishga ruxsat berasizmi?" deb so'raydi (Automation ruxsati).
"""

from __future__ import annotations

import re
import time
from typing import Annotated

from ... import osinfo
from .. import _fuzzy
from ..base import ToolError, registry

CHROMIUM = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Arc", "Vivaldi", "Opera", "Yandex", "Chromium")
SAFARI = ("Safari",)
BROWSER_PROCS = CHROMIUM + SAFARI
SEP, ROW = "\x1f", "\x1e"


def clean_tab_title(name: str) -> str:
    return (name or "").replace("\xa0", " ").strip()


def tab_matches(title: str, query: str) -> bool:
    q = _fuzzy.norm(query)
    if not q:
        return False
    t = _fuzzy.norm(title)
    if q in t:
        return True
    words = [x for x in q.split() if len(x) >= 2]
    return bool(words) and all(x in t for x in words)


def running_browsers() -> list[str]:
    from AppKit import NSWorkspace

    names = {str(a.localizedName() or "") for a in NSWorkspace.sharedWorkspace().runningApplications()}
    return [b for b in BROWSER_PROCS if b in names]


def _title_prop(app: str) -> str:
    return "name" if app in SAFARI else "title"


def tabs_of(app: str) -> list[dict]:
    """[{browser, window (1..), tab (1..), title, url}] — oynalar oldindan orqaga tartibda."""
    tp = _title_prop(app)
    script = f'''set out to ""
tell application {osinfo.as_str(app)}
  set wi to 0
  repeat with w in windows
    set wi to wi + 1
    set ti to 0
    repeat with t in tabs of w
      set ti to ti + 1
      set out to out & wi & "{SEP}" & ti & "{SEP}" & ({tp} of t) & "{SEP}" & (URL of t) & "{ROW}"
    end repeat
  end repeat
end tell
return out'''
    raw = osinfo.osascript(script, timeout=15)
    out = []
    for row in raw.split(ROW):
        parts = row.split(SEP)
        if len(parts) == 4 and parts[0].strip().isdigit():
            out.append({"browser": app, "window": int(parts[0]), "tab": int(parts[1]),
                        "title": clean_tab_title(parts[2]), "url": parts[3].strip()})
    return out


def all_tabs() -> list[dict]:
    out = []
    for app in running_browsers():
        try:
            out += tabs_of(app)
        except osinfo.AppleScriptError:
            continue
    return out


def _select(t: dict) -> None:
    app = osinfo.as_str(t["browser"])
    if t["browser"] in SAFARI:
        body = f"set current tab of window {t['window']} to tab {t['tab']} of window {t['window']}"
    else:
        body = f"set active tab index of window {t['window']} to {t['tab']}"
    osinfo.osascript(f"tell application {app}\n  {body}\n  set index of window {t['window']} to 1\n  activate\n"
                     f"end tell", timeout=10)


@registry.tool(timeout=30)
def list_browser_tabs(filter_text: Annotated[str, "Only tabs whose title contains this (e.g. 'youtube')"] = "") -> dict:
    """List ALL open tabs of the browser windows (Safari, Chrome, Edge...), not only the active one."""
    tabs = all_tabs()
    shown = [t for t in tabs if not filter_text or tab_matches(t["title"], filter_text)
             or tab_matches(t["url"], filter_text)]
    wins: dict[tuple, dict] = {}
    for t in shown:
        e = wins.setdefault((t["browser"], t["window"]), {"browser": t["browser"], "window": t["window"], "tabs": []})
        e["tabs"].append(t["title"][:80])
    for e in wins.values():
        e["count"] = len(e["tabs"])
        e["tabs"] = e["tabs"][:25]
    return {"total_tabs": len(tabs), "matching": len(shown) if filter_text else None,
            "windows": list(wins.values())}


@registry.tool(timeout=60)
def close_browser_tabs(match: Annotated[str, "Close every tab whose title contains this text, e.g. 'youtube'"]) -> dict:
    """Close all browser tabs whose title (or address) matches, in every browser window. Re-checks afterwards."""
    if len(_fuzzy.norm(match)) < 2:
        raise ToolError("Give a word that the tab titles contain (e.g. 'youtube')")
    targets = [t for t in all_tabs() if tab_matches(t["title"], match) or tab_matches(t["url"], match)]
    # oxiridan boshlab yopiladi: oldingi raqamlar o'zgarmaydi
    for t in sorted(targets, key=lambda x: (x["browser"], x["window"], x["tab"]), reverse=True):
        try:
            osinfo.osascript(f"tell application {osinfo.as_str(t['browser'])} to close tab {t['tab']} of window "
                             f"{t['window']}", timeout=8)
        except osinfo.AppleScriptError:
            continue
    time.sleep(0.3)
    left = [t for t in all_tabs() if tab_matches(t["title"], match) or tab_matches(t["url"], match)]
    return {"closed": len(targets) - len(left), "closed_titles": [t["title"][:60] for t in targets[:10]],
            "still_open_matching": len(left), "still_open_titles": [t["title"][:60] for t in left[:5]],
            "note": "cmd+shift+t in the browser reopens a closed tab"}


@registry.tool(timeout=30)
def switch_browser_tab(match: Annotated[str, "Text from the tab title"]) -> dict:
    """Bring a browser tab to the front (activates its window and selects the tab)."""
    hits = [t for t in all_tabs() if tab_matches(t["title"], match) or tab_matches(t["url"], match)]
    if not hits:
        raise ToolError(f"No open tab matches '{match}'")
    _select(hits[0])
    time.sleep(0.3)
    return {"tab": hits[0]["title"], "browser": hits[0]["browser"], "other_matches": len(hits) - 1}


@registry.tool(timeout=20)
def get_browser_url(
    window: Annotated[str, "Browser name (Safari, Google Chrome...); empty = the frontmost browser"] = "",
    tab: Annotated[str, "Optional: text from a tab title - switches to that tab first"] = "",
    copy: Annotated[bool, "Also copy the link to the clipboard"] = False,
) -> dict:
    """Get the web address (link) of the current tab (e.g. to send it to someone)."""
    if tab:
        switch_browser_tab(tab)
    apps = running_browsers()
    if window:
        apps = [a for a in apps if window.strip().lower() in a.lower()] or apps
    if not apps:
        raise ToolError("No browser is open")
    from AppKit import NSWorkspace

    front = str(NSWorkspace.sharedWorkspace().frontmostApplication().localizedName() or "")
    app = front if front in apps else apps[0]
    cur = "current tab" if app in SAFARI else "active tab"
    out = osinfo.osascript(f"tell application {osinfo.as_str(app)} to return (URL of {cur} of front window) & "
                           f'"{SEP}" & ({_title_prop(app)} of {cur} of front window)', timeout=10)
    url, _, title = out.partition(SEP)
    url = url.strip()
    if not url:
        raise ToolError("The current tab has no address")
    if not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.IGNORECASE):
        url = "https://" + url
    if copy:
        from .system import set_clipboard

        set_clipboard(url)
    return {"url": url, "page_title": title.strip(), "browser": app, "copied": copy}

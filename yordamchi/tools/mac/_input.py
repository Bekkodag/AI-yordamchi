"""macOS klaviatura va sichqoncha (Quartz CGEvent). Windows'dagi tools/_input.py bilan bir xil vazifa.

Tugma nomlari Windows uslubida ham qabul qilinadi: model ko'pincha "ctrl+c" deydi — macOS'da bu "cmd+c".
Qoida (``mac_combo``): ctrl+<harf/raqam> va win+... -> cmd; alt -> option; "alt+f4" -> cmd+w; "alt+tab" -> cmd+tab.
Terminal ilovalarida ctrl o'zgarmaydi (u yerda ctrl+c = to'xtatish).
"""

from __future__ import annotations

import time

# macOS virtual tugma kodlari (ANSI klaviatura)
KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13,
    "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25,
    "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "enter": 36,
    "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
    "tab": 48, "space": 49, "`": 50, "backspace": 51, "esc": 53,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111, "home": 115, "pageup": 116, "delete": 117, "end": 119, "pagedown": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
}
KEY_ALIASES = {"return": "enter", "escape": "esc", "del": "delete", "bksp": "backspace", "pgup": "pageup",
               "pgdn": "pagedown", "plus": "=", "minus": "-", "spacebar": "space", "arrowleft": "left",
               "arrowright": "right", "arrowup": "up", "arrowdown": "down"}
MOD_FLAGS = {"cmd": 1 << 20, "shift": 1 << 17, "ctrl": 1 << 18, "option": 1 << 19}
MOD_ALIASES = {"command": "cmd", "meta": "cmd", "super": "cmd", "win": "cmd", "control": "ctrl",
               "alt": "option", "opt": "option"}
TERMINALS = {"terminal", "iterm2", "iterm", "warp", "alacritty", "kitty", "wezterm", "ghostty", "hyper"}


def parse_combo(combo: str) -> tuple[list[str], str]:
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise ValueError("Empty key combination")
    *mods, key = parts
    mods = [MOD_ALIASES.get(m, m) for m in mods]
    for m in mods:
        if m not in MOD_FLAGS:
            raise ValueError(f"Unknown modifier '{m}'")
    key = KEY_ALIASES.get(key, key)
    if key not in KEYCODES:
        raise ValueError(f"Unknown key '{key}'")
    return mods, key


def mac_combo(combo: str, app: str = "") -> str:
    """Windows uslubidagi tugma birikmasini macOS'nikiga o'giradi (yuqoridagi qoida)."""
    raw = combo.replace(" ", "").lower()
    special = {"alt+f4": "cmd+w", "alt+tab": "cmd+tab", "win+d": "cmd+f3", "ctrl+alt+delete": "cmd+option+esc",
               "win+e": "cmd+option+space", "win": "cmd+space"}
    if raw in special:
        return special[raw]
    mods, key = parse_combo(combo)
    if "ctrl" in mods and "cmd" not in mods and app.lower() not in TERMINALS and (len(key) == 1 or key in (
            "tab", "enter", "left", "right", "home", "end", "backspace")):
        if key == "tab":   # ctrl+tab — vkladkalar orasida, macOS'da ham shunday
            return "+".join([*mods, key])
        mods = ["cmd" if m == "ctrl" else m for m in mods]
        if key in ("left", "right", "backspace"):   # so'z bo'yicha harakat: macOS'da option
            mods = ["option" if m == "cmd" else m for m in mods]
        elif key in ("home", "end"):                # hujjat boshi/oxiri: cmd+up/down
            mods, key = [m for m in mods if m != "cmd"] + ["cmd"], {"home": "up", "end": "down"}[key]
    return "+".join([*dict.fromkeys(mods), key])


def _post(ev) -> None:
    import Quartz

    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def key(keycode: int, flags: int = 0) -> None:
    import Quartz

    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, keycode, down)
        Quartz.CGEventSetFlags(ev, flags)
        _post(ev)
        time.sleep(0.01)


def hotkey(combo: str) -> None:
    mods, k = parse_combo(combo)
    flags = 0
    for m in mods:
        flags |= MOD_FLAGS[m]
    key(KEYCODES[k], flags)


def press_name(name: str) -> None:
    hotkey(name)


def type_text(text: str, delay: float = 0.0) -> None:
    """Unicode matn (o'zbek harflari, kirill) — tartibidan qat'i nazar, klaviatura tartibiga bog'liq emas."""
    import Quartz

    for line_i, line in enumerate(text.split("\n")):
        if line_i:
            key(KEYCODES["enter"])
        for i in range(0, len(line), 16):
            chunk = line[i:i + 16]
            for down in (True, False):
                ev = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                Quartz.CGEventKeyboardSetUnicodeString(ev, len(chunk.encode("utf-16-le")) // 2, chunk)
                _post(ev)
            time.sleep(delay or 0.01)


def click(x: float, y: float, button: str = "left", double: bool = False) -> None:
    import Quartz

    btn = Quartz.kCGMouseButtonRight if button == "right" else Quartz.kCGMouseButtonLeft
    down_t = Quartz.kCGEventRightMouseDown if button == "right" else Quartz.kCGEventLeftMouseDown
    up_t = Quartz.kCGEventRightMouseUp if button == "right" else Quartz.kCGEventLeftMouseUp
    _post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (x, y), btn))
    time.sleep(0.03)
    for n in ((1, 2) if double else (1,)):
        for t in (down_t, up_t):
            ev = Quartz.CGEventCreateMouseEvent(None, t, (x, y), btn)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, n)
            _post(ev)
        time.sleep(0.05)


# media tugmalari (NX_KEYTYPE_*): NSEvent "system defined" hodisasi
MEDIA_KEYS = {"play_pause": 16, "next_track": 17, "prev_track": 18, "stop": 16}


def media_key(name: str) -> None:
    import Quartz
    from AppKit import NSEvent

    code = MEDIA_KEYS[name]
    for down in (True, False):
        flags = 0xA00 if down else 0xB00
        ev = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            14, (0, 0), flags, 0, 0, None, 8, (code << 16) | (flags & 0xFF00), -1)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev.CGEvent())
        time.sleep(0.02)

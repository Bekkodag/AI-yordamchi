"""Kill switch: global hotkey (default Ctrl+Alt+X; macOS'da Control+Option+X) joriy vazifani darhol to'xtatadi."""

from __future__ import annotations

import ctypes
import sys
import threading
from typing import Callable

if sys.platform == "win32":
    from ctypes import wintypes

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

user32 = ctypes.WinDLL("user32", use_last_error=True) if sys.platform == "win32" else None


# macOS CGEvent bayroqlari
MAC_SHIFT, MAC_CTRL, MAC_OPTION, MAC_CMD = 1 << 17, 1 << 18, 1 << 19, 1 << 20
_MAC_ALL = MAC_SHIFT | MAC_CTRL | MAC_OPTION | MAC_CMD


def mac_hotkey_spec(modifiers: int, vk: int) -> tuple[int, int]:
    """Windows modifikatorlari + harf -> (macOS bayroqlari, macOS tugma kodi). Ctrl+Alt+X -> Control+Option+X."""
    from .tools.mac._input import KEYCODES

    flags = 0
    for bit, f in ((MOD_CONTROL, MAC_CTRL), (MOD_ALT, MAC_OPTION), (MOD_SHIFT, MAC_SHIFT), (MOD_WIN, MAC_CMD)):
        if modifiers & bit:
            flags |= f
    ch = chr(vk).lower()
    if ch not in KEYCODES:
        raise ValueError(f"unsupported hotkey key '{ch}'")
    return flags, KEYCODES[ch]


def mac_hotkey_hit(flags: int, keycode: int, want_flags: int, want_code: int) -> bool:
    """Tugma kodi bo'yicha (belgi emas: Option+X "≈" beradi) va modifikatorlar aynan mos."""
    return keycode == want_code and (flags & _MAC_ALL) == want_flags


class _MacHotkey(threading.Thread):
    """macOS: Quartz event tap (faqat tinglaydi). Tugma kodi bo'yicha solishtiradi — klaviatura tartibiga bog'liq emas.

    pynput ishlatilmaydi: u Option bosilgandagi belgini ("≈") kutadi va yangi macOS'da fon oqimidan
    klaviatura tartibini so'raganda jarayonni yiqitadi. Accessibility (yoki Input Monitoring) ruxsati kerak;
    bo'lmasa — xato yoziladi, yordamchi baribir ishlaydi.
    """

    def __init__(self, callback: Callable[[], None], modifiers: int = MOD_CONTROL | MOD_ALT,
                 vk: int = ord("X")) -> None:
        super().__init__(daemon=True, name="kill-switch")
        self.callback = callback
        self.want_flags, self.want_code = mac_hotkey_spec(modifiers, vk)
        self.registered = threading.Event()
        self.error: str | None = None
        self._loop = None
        self._tap = None

    def _on_event(self, proxy, etype, event, refcon):  # noqa: ANN001
        import Quartz

        if etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            if self._tap is not None:
                Quartz.CGEventTapEnable(self._tap, True)
            return event
        try:
            if etype == Quartz.kCGEventKeyDown and not Quartz.CGEventGetIntegerValueField(
                    event, Quartz.kCGKeyboardEventAutorepeat):
                code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
                if mac_hotkey_hit(int(Quartz.CGEventGetFlags(event)), int(code), self.want_flags, self.want_code):
                    threading.Thread(target=self._fire, daemon=True).start()
        except Exception:  # noqa: BLE001
            pass
        return event

    def _fire(self) -> None:
        try:
            self.callback()
        except Exception:  # noqa: BLE001
            pass

    def run(self) -> None:
        try:
            import Quartz

            self._tap = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                                                Quartz.kCGEventTapOptionListenOnly,
                                                Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown), self._on_event, None)
            if self._tap is None:
                self.error = ("no permission: System Settings > Privacy & Security > Accessibility "
                              "(and Input Monitoring) - enable your terminal app, then restart")
                self.registered.set()
                return
            src = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
            self._loop = Quartz.CFRunLoopGetCurrent()
            Quartz.CFRunLoopAddSource(self._loop, src, Quartz.kCFRunLoopCommonModes)
            Quartz.CGEventTapEnable(self._tap, True)
        except Exception as e:  # noqa: BLE001
            self.error = f"global hotkey unavailable: {type(e).__name__}: {e}"
            self.registered.set()
            return
        self.registered.set()
        Quartz.CFRunLoopRun()

    def stop(self) -> None:
        if self._loop is not None:
            import Quartz

            Quartz.CFRunLoopStop(self._loop)


class _WinHotkey(threading.Thread):
    def __init__(self, callback: Callable[[], None], modifiers: int = MOD_CONTROL | MOD_ALT,
                 vk: int = ord("X")) -> None:
        super().__init__(daemon=True, name="kill-switch")
        self.callback, self.modifiers, self.vk = callback, modifiers, vk
        self.registered = threading.Event()
        self.error: str | None = None
        self._tid = 0

    def run(self) -> None:
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, self.modifiers | MOD_NOREPEAT, self.vk):
            self.error = f"RegisterHotKey failed ({ctypes.get_last_error()}); hotkey may be taken"
            self.registered.set()
            return
        self.registered.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    try:
                        self.callback()
                    except Exception:  # noqa: BLE001
                        pass
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self) -> None:
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)


GlobalHotkey = _WinHotkey if sys.platform == "win32" else _MacHotkey

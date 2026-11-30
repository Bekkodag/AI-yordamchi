"""macOS Accessibility (AXUIElement) yordamchilari — pyobjc orqali.

Ruxsat: System Settings > Privacy & Security > Accessibility — yordamchini ishga tushirgan dastur
(Terminal / iTerm / Python) yoqilgan bo'lishi kerak. Bo'lmasa oynalar va tugmalar ko'rinmaydi.
"""

from __future__ import annotations

from ..base import ToolError

ACCESS_HINT = ("macOS Accessibility permission is missing: System Settings > Privacy & Security > Accessibility - "
               "turn on the app that runs the assistant (Terminal/iTerm/Python), then restart the assistant.")

_prompted = False


def trusted(prompt: bool = True) -> bool:
    global _prompted
    from ApplicationServices import AXIsProcessTrusted, AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt

    if AXIsProcessTrusted():
        return True
    if prompt and not _prompted:  # tizim oynasini bir marta ko'rsatadi
        _prompted = True
        AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
    return False


def require() -> None:
    if not trusted():
        raise ToolError(ACCESS_HINT)


def app_element(pid: int, timeout: float = 0.8):
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetMessagingTimeout

    el = AXUIElementCreateApplication(pid)
    try:
        AXUIElementSetMessagingTimeout(el, timeout)  # osilib qolgan ilova butun yordamchini to'xtatmasin
    except Exception:  # noqa: BLE001
        pass
    return el


def attr(el, name: str):
    from ApplicationServices import AXUIElementCopyAttributeValue

    try:
        err, v = AXUIElementCopyAttributeValue(el, name, None)
    except Exception:  # noqa: BLE001
        return None
    return v if err == 0 else None


def set_attr(el, name: str, value) -> bool:
    from ApplicationServices import AXUIElementSetAttributeValue

    try:
        return AXUIElementSetAttributeValue(el, name, value) == 0
    except Exception:  # noqa: BLE001
        return False


def actions(el) -> list[str]:
    from ApplicationServices import AXUIElementCopyActionNames

    try:
        err, names = AXUIElementCopyActionNames(el, None)
    except Exception:  # noqa: BLE001
        return []
    return list(names or []) if err == 0 else []


def perform(el, action: str) -> bool:
    from ApplicationServices import AXUIElementPerformAction

    try:
        return AXUIElementPerformAction(el, action) == 0
    except Exception:  # noqa: BLE001
        return False


def _unpack(v, kind):
    from ApplicationServices import AXValueGetValue

    if v is None:
        return None
    try:
        ok, s = AXValueGetValue(v, kind, None)
    except Exception:  # noqa: BLE001
        return None
    return s if ok else None


def frame(el) -> tuple[float, float, float, float] | None:
    """(x, y, w, h) — ekran koordinatalari, yuqori-chap burchakdan (CGEvent bilan bir xil)."""
    from ApplicationServices import kAXValueCGPointType, kAXValueCGSizeType

    p = _unpack(attr(el, "AXPosition"), kAXValueCGPointType)
    s = _unpack(attr(el, "AXSize"), kAXValueCGSizeType)
    if p is None or s is None:
        return None
    return (float(p.x), float(p.y), float(s.width), float(s.height))


def set_frame(el, x: float, y: float, w: float, h: float) -> bool:
    from ApplicationServices import AXValueCreate, kAXValueCGPointType, kAXValueCGSizeType

    ok1 = set_attr(el, "AXPosition", AXValueCreate(kAXValueCGPointType, (x, y)))
    ok2 = set_attr(el, "AXSize", AXValueCreate(kAXValueCGSizeType, (w, h)))
    return ok1 and ok2


def text(v) -> str:
    if v is None:
        return ""
    try:
        return str(v).strip()
    except Exception:  # noqa: BLE001
        return ""


def name_of(el) -> str:
    """Element nomi: sarlavha, tavsif, placeholder yoki yorliq elementi."""
    for a in ("AXTitle", "AXDescription", "AXPlaceholderValue", "AXHelp"):
        t = text(attr(el, a))
        if t:
            return t
    lbl = attr(el, "AXTitleUIElement")
    if lbl is not None:
        t = text(attr(lbl, "AXValue")) or text(attr(lbl, "AXTitle"))
        if t:
            return t
    return ""


def children(el) -> list:
    return list(attr(el, "AXChildren") or [])


def focused_element():
    from ApplicationServices import AXUIElementCreateSystemWide

    return attr(AXUIElementCreateSystemWide(), "AXFocusedUIElement")

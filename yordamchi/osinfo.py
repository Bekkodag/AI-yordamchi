"""Qaysi OS'da ishlayapmiz va OS'ga bog'liq kichik yordamchilar (Windows / macOS).

Windows'ga xos vositalar (win32, UIAutomation) faqat Windows'da yuklanadi; macOS'da ularning o'rnini
``tools/mac`` paketidagi vositalar (AppleScript, Quartz, Accessibility API) egallaydi — nomlari bir xil,
shuning uchun agent, skill va panel ikkala tizimda ham bir xil ishlaydi.
"""

from __future__ import annotations

import os
import subprocess
import sys

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
OS_NAME = "Windows" if IS_WIN else ("macOS" if IS_MAC else "Linux")


class AppleScriptError(RuntimeError):
    pass


def open_default(target: str) -> None:
    """Fayl, papka yoki URL'ni standart dastur bilan ochadi (Windows: startfile, macOS: open)."""
    if IS_WIN:
        os.startfile(target)  # noqa: S606
    elif IS_MAC:
        subprocess.run(["open", target], check=True, capture_output=True, timeout=20)
    else:
        subprocess.Popen(["xdg-open", target])  # noqa: S603,S607


def osascript(script: str, timeout: float = 15, lang: str = "AppleScript") -> str:
    """AppleScript (yoki lang="JavaScript" — JXA) bajaradi va natija matnini qaytaradi."""
    try:
        r = subprocess.run(["osascript", "-l", lang, "-e", script], capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise AppleScriptError("AppleScript timed out") from e
    if r.returncode != 0:
        err = (r.stderr or "").strip()
        if "-1743" in err or "not allowed" in err.lower() or "-25211" in err:
            err += (" | macOS ruxsat bermadi: System Settings > Privacy & Security > Automation / Accessibility "
                    "bo'limida terminal (yoki Python) ga ruxsat bering.")
        raise AppleScriptError(err or f"osascript exit {r.returncode}")
    return r.stdout.rstrip("\n")


def as_str(s: str) -> str:
    """Python satrini AppleScript satr literaliga aylantiradi."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


__all__ = ["IS_WIN", "IS_MAC", "OS_NAME", "AppleScriptError", "open_default", "osascript", "as_str"]

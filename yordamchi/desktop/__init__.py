"""Desktop maskot: ekranda doim turadigan shaffof, ramkasiz oyna (Electron, `desktop/` papkasi).

Alohida jarayon: maskot yopilsa yoki yiqilsa ham yordamchi ishlashda davom etadi. Yordamchi bilan
boshqaruv paneli API'si orqali gaplashadi (token bilan): holat va ovoz darajasi `/api/live` WebSocket'idan,
buyruqlar `/api/chat`, mikrofon `/api/voice/listen`. Sahifa — `webui/overlay.html` (canvas animatsiya),
oddiy brauzerda ham ochiladi: /overlay.

O'rnatish (bir marta, Node.js kerak):  cd desktop && npm install
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..settings import DATA_DIR

DESKTOP_DIR = Path(__file__).resolve().parents[2] / "desktop"


def electron_path() -> Path | None:
    """O'rnatilgan Electron (desktop/node_modules) yoki None."""
    dist = DESKTOP_DIR / "node_modules" / "electron" / "dist"
    exe = {"win32": "electron.exe", "darwin": "Electron.app/Contents/MacOS/Electron"}.get(sys.platform, "electron")
    p = dist / exe
    return p if p.exists() else None


def install_hint() -> str:
    if not shutil.which("npm"):
        return "Desktop maskot uchun Node.js kerak (https://nodejs.org), so'ng:  cd desktop && npm install"
    return "Desktop maskotni o'rnatish (bir marta):  cd desktop && npm install"


def spawn() -> subprocess.Popen | None:
    """Maskotni alohida jarayonda ochadi. Electron o'rnatilmagan bo'lsa — None (yordamchi ishlayveradi)."""
    exe = electron_path()
    if exe is None:
        return None
    # YORDAMCHI_PARENT: yordamchi majburan yopilsa (o'ldirilsa) maskot ham o'zi yopiladi — ekranda yetim qolmaydi
    env = dict(os.environ, YORDAMCHI_DATA=str(DATA_DIR), YORDAMCHI_PARENT=str(os.getpid()))
    env.pop("ELECTRON_RUN_AS_NODE", None)
    try:
        return subprocess.Popen([str(exe), str(DESKTOP_DIR)], cwd=str(DESKTOP_DIR), env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None


def stop(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def run() -> int:
    """`python -m yordamchi.desktop` — ishlab turgan yordamchiga maskotni ulash."""
    proc = spawn()
    if proc is None:
        print(install_hint(), file=sys.stderr)
        return 2
    try:
        return proc.wait()
    except KeyboardInterrupt:
        stop(proc)
        return 0

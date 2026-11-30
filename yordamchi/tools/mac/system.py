"""macOS: ovoz, media tugmalari, holat, quvvat, ekran yorqinligi, bufer (Windows'dagi tools/system.py o'rnida)."""

from __future__ import annotations

import shutil
import subprocess
import time
from typing import Annotated, Literal

import psutil

from ...osinfo import AppleScriptError, osascript
from ..base import Risk, ToolError, registry
from . import _input


# --------------------------------------------------------------------------- audio

def _vol_state() -> dict:
    out = osascript("set s to get volume settings\nreturn (output volume of s as text) & \",\" & "
                    "(output muted of s as text)")
    vol, muted = (out.split(",") + ["false"])[:2]
    try:
        v = int(vol)
    except ValueError:  # "missing value" — chiqish qurilmasi ovozni boshqarmaydi (HDMI va h.k.)
        raise ToolError("This audio output does not support volume control") from None
    return {"volume_percent": v, "muted": muted.strip() == "true"}


@registry.tool()
def get_volume() -> dict:
    """Current system volume (percent) and mute state."""
    return _vol_state()


def _big_drop(a: dict) -> bool:
    p, c = a.get("percent"), a.get("change")
    try:
        return (p is not None and int(float(p)) < 10) or (c is not None and int(float(c)) <= -50)
    except (TypeError, ValueError):
        return False


def _vol_text(a: dict) -> str:
    return (f"Ovozni {a['percent']} foizga tushirish" if a.get("percent") is not None
            else f"Ovozni {abs(int(float(a.get('change', 0))))} foizga pasaytirish")


@registry.tool(risk=Risk.CONFIRM, confirm_if=_big_drop, confirm=_vol_text)
def set_volume(
    percent: Annotated[int | None, "Absolute volume 0-100"] = None,
    change: Annotated[int | None, "Relative change, e.g. +10 or -20"] = None,
) -> dict:
    """Set system volume to an absolute percent, or change it relatively. Unmutes the speakers."""
    if percent is None and change is None:
        raise ToolError("Give percent or change")
    cur = _vol_state()["volume_percent"]
    target = max(0, min(100, int(percent if percent is not None else cur + int(change or 0))))
    osascript(f"set volume output volume {target}" + (" without output muted" if target > 0 else ""))
    st = _vol_state()
    return {"previous_percent": cur, **st, "verified": abs(st["volume_percent"] - target) <= 2}


@registry.tool()
def mute(on: Annotated[bool, "true = mute, false = unmute"] = True) -> dict:
    """Mute or unmute system sound."""
    osascript(f"set volume output muted {'true' if on else 'false'}")
    st = _vol_state()
    return {**st, "verified": st["muted"] == on}


_PLAYERS = ("Music", "Spotify")


def _player_state() -> dict[str, str]:
    """Music / Spotify ochiq bo'lsa — holati (playing/paused). Ishlamayotgan ilovani ishga tushirmaydi."""
    out = {}
    for app in _PLAYERS:
        try:
            st = osascript(f'if application "{app}" is running then tell application "{app}" to return '
                           f'(player state as text)', timeout=4)
        except AppleScriptError:
            continue
        if st:
            out[app] = st
    return out


@registry.tool()
def media_control(action: Literal["play_pause", "next_track", "prev_track", "stop"]) -> dict:
    """Send a media key to the current player (Music, Spotify, a YouTube page in the browser...).
    To start a specific song on YouTube use youtube_play instead."""
    before = _player_state()
    _input.media_key(action)
    time.sleep(0.8)
    after = _player_state()
    playing = sorted(a for a, s in after.items() if s == "playing")
    return {"sent": action, "via": "media_key", "players_before": before, "players_now": after,
            "end_conversation": bool(playing) and not any(s == "playing" for s in before.values()),
            "note": "macOS cannot tell which app makes sound; Music/Spotify state is shown when they are open. "
                    "For a browser video check the page with read_screen_text."}


@registry.tool()
def audio_status() -> dict:
    """Volume and the state of Music/Spotify (macOS cannot list which apps produce sound)."""
    st = _player_state()
    return {"playing": any(s == "playing" for s in st.values()), "players": st, **_vol_state()}


# --------------------------------------------------------------------------- status

@registry.tool()
def system_status() -> dict:
    """CPU, memory, disk, battery and uptime."""
    vm = psutil.virtual_memory()
    du = psutil.disk_usage("/")
    out = {
        "cpu_percent": psutil.cpu_percent(interval=0.4),
        "memory_used_percent": vm.percent,
        "memory_total_gb": round(vm.total / 2**30, 1),
        "disk_free_gb": round(du.free / 2**30, 1),
        "disk_used_percent": du.percent,
        "uptime_hours": round((time.time() - psutil.boot_time()) / 3600, 1),
    }
    b = psutil.sensors_battery()
    if b:
        out["battery_percent"] = round(b.percent)
        out["charging"] = bool(b.power_plugged)
    return out


@registry.tool()
def top_processes(sort_by: Literal["memory", "cpu"] = "memory", limit: int = 8) -> dict:
    """Processes using the most memory or CPU."""
    procs = list(psutil.process_iter(["name", "memory_info"]))
    if sort_by == "cpu":
        for p in procs:
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass
        time.sleep(0.5)
    rows = []
    for p in procs:
        try:
            rows.append({"name": p.info["name"], "pid": p.pid,
                         "memory_mb": round(p.info["memory_info"].rss / 2**20) if p.info["memory_info"] else 0,
                         "cpu_percent": p.cpu_percent(None) if sort_by == "cpu" else None})
        except psutil.Error:
            continue
    key = (lambda r: r["cpu_percent"] or 0) if sort_by == "cpu" else (lambda r: r["memory_mb"])
    rows.sort(key=key, reverse=True)
    return {"processes": rows[:max(1, min(limit, 20))]}


# --------------------------------------------------------------------------- session / power

@registry.tool()
def lock_screen() -> dict:
    """Lock the Mac (Control+Command+Q)."""
    _input.hotkey("ctrl+cmd+q")
    return {"locked": True, "end_conversation": True}


_POWER = {
    "shutdown": 'tell application "System Events" to shut down',
    "restart": 'tell application "System Events" to restart',
    "sign_out": 'tell application "System Events" to log out',
    "sleep": 'tell application "System Events" to sleep',
}
_POWER_UZ = {"shutdown": "kompyuterni o'chirish", "restart": "kompyuterni qayta yuklash",
             "sign_out": "tizimdan chiqish", "sleep": "uyqu rejimiga o'tkazish"}


@registry.tool(risk=Risk.CONFIRM, confirm=lambda a: _POWER_UZ.get(a.get("action"), str(a)))
def power_action(action: Literal["shutdown", "restart", "sleep", "sign_out"]) -> dict:
    """Shut down, restart, sleep or sign out. Always asks the user to confirm."""
    osascript(_POWER[action], timeout=20)
    return {"action": action, "started": True, "end_conversation": True}


@registry.tool()
def set_brightness(percent: Annotated[int, "Screen brightness 0-100 (built-in display)"]) -> dict:
    """Set built-in display brightness. Needs the free `brightness` tool (brew install brightness)."""
    p = max(0, min(100, int(percent)))
    exe = shutil.which("brightness")
    if not exe:
        raise ToolError("Brightness control needs the 'brightness' command: brew install brightness")
    r = subprocess.run([exe, f"{p / 100:.2f}"], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise ToolError("Brightness control not supported on this display")
    return {"brightness_percent": p}


# --------------------------------------------------------------------------- clipboard

@registry.tool()
def get_clipboard() -> dict:
    """Read text from the clipboard."""
    r = subprocess.run(["pbpaste"], capture_output=True, timeout=5)
    t = r.stdout.decode("utf-8", "replace")
    if not t:
        return {"text": None, "note": "Clipboard has no text"}
    return {"text": t[:4000], "length": len(t)}


@registry.tool()
def set_clipboard(text: str) -> dict:
    """Copy text to the clipboard."""
    subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=5)
    return {"copied_chars": len(text)}

"""macOS: terminal buyrug'i (zsh) — boshqa vosita to'g'ri kelmaganda. Har doim tasdiq so'raydi."""

from __future__ import annotations

import subprocess
from typing import Annotated

from ..base import Risk, registry


@registry.tool(risk=Risk.CONFIRM, timeout=130,
               confirm=lambda a: f"Terminal buyrug'ini bajarish:\n    {a.get('command')}")
def run_shell(
    command: Annotated[str, "zsh command (macOS), e.g. 'ls ~/Downloads' or 'networksetup -getairportnetwork en0'"],
    timeout_seconds: int = 60,
) -> dict:
    """Run a macOS terminal (zsh) command and return its output. Use ONLY when no other tool can do the job.
    AppleScript: osascript -e '...'. Uzbek apostrophes inside single quotes: use double quotes instead."""
    try:
        r = subprocess.run(["/bin/zsh", "-c", command], capture_output=True,
                           timeout=max(5, min(timeout_seconds, 120)))
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timed out"}
    out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    return {"ok": r.returncode == 0, "exit_code": r.returncode,
            "stdout": out[-3000:], "stderr": err[-1500:], "truncated": len(out) > 3000}

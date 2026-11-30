"""macOS qatlami: Windows'da ham tekshiriladigan qismlar (pyobjc kerak emas).

- tugma birikmalarini o'girish (ctrl+c -> cmd+c, terminalda emas);
- AppleScript satr qochirishi;
- tizim ko'rsatmasi macOS'ga moslashadi;
- kill switch yozuvi;
- `sys.platform = "darwin"` bilan alohida jarayonda: barcha vositalar import bo'ladi (pyobjc'siz),
  Windows modullari yuklanmaydi va vositalar nomlari Windows'dagi bilan bir xil.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from yordamchi.tools.mac import _input as mi

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("combo,app,expected", [
    ("ctrl+c", "", "cmd+c"),
    ("ctrl+v", "Telegram", "cmd+v"),
    ("ctrl+shift+t", "Google Chrome", "cmd+shift+t"),
    ("ctrl+c", "Terminal", "ctrl+c"),            # terminalda ctrl+c = to'xtatish
    ("ctrl+tab", "Safari", "ctrl+tab"),
    ("ctrl+left", "", "option+left"),
    ("ctrl+home", "", "cmd+up"),
    ("alt+f4", "", "cmd+w"),
    ("alt+tab", "", "cmd+tab"),
    ("win", "", "cmd+space"),
    ("cmd+s", "", "cmd+s"),
    ("enter", "", "enter"),
    ("pageup", "", "pageup"),
    ("f5", "", "f5"),
])
def test_mac_combo(combo, app, expected):
    assert mi.mac_combo(combo, app) == expected


def test_parse_combo_errors():
    assert mi.parse_combo("Command + Shift + Return") == (["cmd", "shift"], "enter")
    with pytest.raises(ValueError):
        mi.parse_combo("hyper+x")
    with pytest.raises(ValueError):
        mi.parse_combo("ctrl+nosuchkey")


def test_applescript_quoting():
    from yordamchi.osinfo import as_str

    assert as_str('say "hi" \\ ok') == '"say \\"hi\\" \\\\ ok"'


def test_prompt_for_mac(monkeypatch):
    from yordamchi import agent, osinfo

    sample = ("You are X, a voice assistant that fully controls the user's Windows 11 computer.\n"
              "- Use run_powershell only when needed. press_keys ctrl+v here.\n\nAnswer style (spoken):\n- short")
    monkeypatch.setattr(osinfo, "IS_MAC", False)
    assert agent.for_platform(sample) == sample
    monkeypatch.setattr(osinfo, "IS_MAC", True)
    out = agent.for_platform(sample)
    assert "Mac (macOS)" in out and "run_shell" in out and "cmd+v" in out
    assert "run_powershell" not in out and "Windows 11" not in out
    assert out.index("macOS specifics") < out.index("Answer style")


def test_full_prompt_has_no_windows_shortcuts_on_mac(monkeypatch):
    from yordamchi import agent, osinfo

    monkeypatch.setattr(osinfo, "IS_MAC", True)
    out = agent.for_platform(agent.SYSTEM_PROMPT)
    assert "run_powershell" not in out and "Windows 11" not in out
    assert "press_keys ctrl+v" not in out


def test_pynput_combo():
    from yordamchi.safety import MOD_ALT, MOD_CONTROL, pynput_combo

    assert pynput_combo(MOD_CONTROL | MOD_ALT, ord("X")) == "<ctrl>+<alt>+x"


_PROBE = r"""
import json, sys
# stdlib/uchinchi tomon modullari platformani import paytida tekshiradi (urllib -> _scproxy) — oldin yuklaymiz
import urllib.request, asyncio, subprocess, ssl, ctypes, ctypes.wintypes, psutil, httpx, openai  # noqa
sys.platform = "darwin"
import os
from yordamchi.tools import load_all
reg = load_all()
mods = {t.name: t.fn.__module__ for t in reg.all() if t.source == "core"}
win_loaded = [m for m in sys.modules if m.split(".")[0] in ("win32api", "win32gui", "win32con", "win32process", "win32clipboard", "uiautomation", "pycaw", "comtypes", "winrt")]
import yordamchi.tools.windows as w
from yordamchi.tool_router import group_of
groups = {t.name: group_of(t) for t in reg.all() if t.source == "core"}
print(json.dumps({"mods": mods, "win_loaded": win_loaded, "windows_mod": w.__name__, "groups": groups}))
"""


def _tool_names_windows() -> set[str]:
    from yordamchi.tools import load_all

    return {t.name for t in load_all().all() if t.source == "core"}


def test_mac_toolset_imports_without_pyobjc_and_matches_windows():
    r = subprocess.run([sys.executable, "-c", _PROBE], capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    data = json.loads(r.stdout.strip().splitlines()[-1])
    assert data["windows_mod"] == "yordamchi.tools.mac.windows"
    assert not data["win_loaded"], data["win_loaded"]
    mac = set(data["mods"])
    win = _tool_names_windows()
    # Windows'da run_powershell, macOS'da run_shell; qolganlari bir xil
    assert mac - win == {"run_shell"}
    assert win - mac == {"run_powershell"}
    for name in ("list_windows", "get_ui_elements", "type_text", "press_keys", "open_app", "set_volume",
                 "list_browser_tabs", "run_shell"):
        assert ".mac." in data["mods"][name], (name, data["mods"][name])
    # dinamik vositalar guruhlari Windows'dagidek
    assert data["groups"]["press_keys"] == "windows"
    assert data["groups"]["open_app"] == "apps"
    assert data["groups"]["run_shell"] == "shell"
    assert data["groups"]["get_browser_url"] == "browser"


def test_mac_known_folders(monkeypatch):
    from yordamchi.tools import files

    monkeypatch.setattr(files, "_IS_WIN", False)
    assert files.known_folder("videos") == Path.home() / "Movies"
    assert files.known_folder("downloads") == Path.home() / "Downloads"


def test_scan_apps(tmp_path):
    import importlib

    for n in ("Telegram.app", "Safari.app", "Uninstall Foo.app"):
        (tmp_path / n).mkdir()
    (tmp_path / "Microsoft Office").mkdir()
    (tmp_path / "Microsoft Office" / "Microsoft Word.app").mkdir()
    # apps.py vositalarni registry'ga yozmasligi uchun faqat funksiyani alohida yuklaymiz
    src = (ROOT / "yordamchi/tools/mac/apps.py").read_text(encoding="utf-8")
    start = src.index("@dataclass(frozen=True)")
    end = src.index("class AppIndex")
    ns: dict = {}
    exec("from __future__ import annotations\nfrom dataclasses import dataclass\nfrom pathlib import Path\n"  # noqa: S102
         "_SKIP_WORDS = ('uninstall',)\nEXTRA_APPS = []\nAPP_DIRS = []\n" + src[start:end], ns)
    names = sorted(a.name for a in ns["scan_apps"]([str(tmp_path)]))
    assert names == ["Microsoft Word", "Safari", "Telegram"]
    importlib.invalidate_caches()


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_tool_executor_works_without_comtypes(monkeypatch, platform):
    """Vosita oqimining initializer'i Windows'dan boshqa OS'da comtypes'ga tegmasin.

    Aks holda ThreadPoolExecutor BrokenThreadPool bo'lib qoladi va birorta vosita bajarilmaydi.
    """
    from concurrent.futures import ThreadPoolExecutor

    from yordamchi.runtime import _com_init

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setitem(sys.modules, "comtypes", None)   # import comtypes -> ImportError
    with ThreadPoolExecutor(max_workers=1, initializer=_com_init) as ex:
        assert ex.submit(lambda: 42).result(timeout=5) == 42


_OPEN_PROBE = r"""
import json, sys
import urllib.request, asyncio, subprocess, ssl, ctypes, ctypes.wintypes, psutil, httpx, openai  # noqa
sys.platform = "darwin"
from yordamchi.tools import load_all
load_all()
from yordamchi.tools.mac import _ax, apps

calls = []
_ax.trusted = lambda prompt=True: False          # Accessibility ruxsati yo'q
apps.list_top_windows = apps.find_windows = lambda *a, **k: (_ for _ in ()).throw(AssertionError("AX used"))
apps.index.search = lambda q: [(1.0, apps.App("Telegram", "/Applications/Telegram.app"))]
apps.subprocess.run = lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
res = apps.open_app("telegram")
print(json.dumps({"res": res, "calls": calls, "alias": apps.ALIASES.get("klod")}))
"""


def test_open_app_launches_without_accessibility():
    r = subprocess.run([sys.executable, "-c", _OPEN_PROBE], capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    data = json.loads(r.stdout.strip().splitlines()[-1])
    assert data["calls"] == [["open", "-a", "/Applications/Telegram.app"]]
    assert data["res"]["launched"] is True and data["res"].get("ok") is not False
    assert "Accessibility" in data["res"]["note"]
    assert data["alias"] == "claude"

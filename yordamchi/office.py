"""Kompyuterdagi ofis dasturlari: Microsoft Office, LibreOffice, OnlyOffice, WPS va boshqalar.

Har kimda boshqacha: yordamchi "Word" deb faraz qilmasligi kerak. Shu modul o'rnatilgan paketlarni (Start menyu
indeksi + standart registr yo'llari) va .docx/.xlsx/.pptx qaysi dastur bilan ochilishini aniqlaydi.
Natija tizim ko'rsatmasiga bir qator bo'lib qo'shiladi va eski formatlarni (.doc/.xls/.ppt) o'qishda
ishlatiladi: MS Office bo'lmasa — LibreOffice'ning yashirin konvertori (soffice --headless).
Bir marta aniqlanadi (kesh), qayta ishga tushganda yangilanadi.
"""

from __future__ import annotations

import ctypes
import re
import sys
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path

SUITES = [
    # (nom, Start menyu nomi naqshi, exe naqshi)
    ("Microsoft Office", re.compile(r"^(microsoft )?(word|excel|powerpoint)\b", re.I),
     re.compile(r"winword|excel\.exe|powerpnt", re.I)),
    ("LibreOffice", re.compile(r"libreoffice", re.I), re.compile(r"soffice|libreoffice", re.I)),
    ("OnlyOffice", re.compile(r"onlyoffice", re.I), re.compile(r"desktopeditors|onlyoffice", re.I)),
    ("WPS Office", re.compile(r"^wps\b", re.I), re.compile(r"\\wps\.exe|kingsoft|wps office", re.I)),
    ("Apache OpenOffice", re.compile(r"openoffice", re.I), re.compile(r"openoffice", re.I)),
    ("Apple iWork", re.compile(r"^(pages|numbers|keynote)$", re.I), re.compile(r"/(pages|numbers|keynote)\.app", re.I)),
]

_SOFFICE_GUESSES = ["/Applications/LibreOffice.app/Contents/MacOS/soffice",
                    r"C:\Program Files\LibreOffice\program\soffice.exe",
                    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
                    r"C:\Program Files\OpenOffice 4\program\soffice.exe"]


def _assoc_exe(ext: str) -> str:
    """Bu kengaytma qaysi exe bilan ochiladi (Windows'ning o'z javobi)."""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        # ASSOCSTR_EXECUTABLE = 2
        if ctypes.windll.shlwapi.AssocQueryStringW(0, 2, ext, None, buf, ctypes.byref(size)) == 0:
            return buf.value
    except (AttributeError, OSError):
        pass
    return ""


def _suite_of(text: str) -> str | None:
    for name, _, exe_re in SUITES:
        if exe_re.search(text or ""):
            return name
    return None


@lru_cache(maxsize=1)
def detect() -> dict:
    found: dict[str, list[str]] = {}
    try:
        from .tools.apps import index

        for a in index.load():
            for name, name_re, exe_re in SUITES:
                if name_re.search(a.name) or exe_re.search(a.app_id):
                    found.setdefault(name, [])
                    if len(found[name]) < 6 and a.name not in found[name]:
                        found[name].append(a.name)
    except Exception:  # noqa: BLE001
        pass
    soffice = next((p for p in _SOFFICE_GUESSES if Path(p).exists()), "")
    if soffice:
        found.setdefault("LibreOffice" if "LibreOffice" in soffice else "Apache OpenOffice", [])
    if sys.platform == "darwin":
        return {"suites": found, "defaults": {}, "soffice": soffice, "ms_office": "Microsoft Office" in found}
    defaults = {}
    for ext in (".docx", ".xlsx", ".pptx", ".pdf"):
        exe = _assoc_exe(ext)
        if exe:
            defaults[ext] = {"exe": Path(exe).name, "suite": _suite_of(exe)}
    return {"suites": found, "defaults": defaults, "soffice": soffice,
            "ms_office": "Microsoft Office" in found}


def prompt_line() -> str:
    """Tizim ko'rsatmasi uchun qisqa qator."""
    d = detect()
    if not d["suites"]:
        return ("Office apps: none found - Word/Excel files can still be READ with read_document; to open them "
                "use open_path (Windows picks an app).")
    parts = [f"{k} ({', '.join(v[:3])})" if v else k for k, v in d["suites"].items()]
    dflt = d["defaults"].get(".docx")
    line = "Office apps on this PC: " + "; ".join(parts) + "."
    if dflt:
        line += f" .docx opens with {dflt['suite'] or dflt['exe']}."
    line += " Use these names - do not assume Microsoft Word."
    return line


def convert_with_soffice(src: Path, to: str = "docx") -> Path:
    """LibreOffice yashirin rejimda faylni boshqa formatga o'tkazadi (eski .doc -> .docx)."""
    import subprocess
    import tempfile

    exe = detect()["soffice"]
    if not exe:
        raise FileNotFoundError("LibreOffice not found")
    out = Path(tempfile.mkdtemp(prefix="yordamchi-conv-"))
    subprocess.run([exe, "--headless", "--norestore", "--convert-to", to, "--outdir", str(out), str(src)],
                   capture_output=True, timeout=90, creationflags=0x08000000 if sys.platform == "win32" else 0)
    res = out / (src.stem + "." + to)
    if not res.exists():
        raise RuntimeError("conversion failed")
    return res


__all__ = ["detect", "prompt_line", "convert_with_soffice"]

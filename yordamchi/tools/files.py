"""Fayllar va papkalar: qidirish, ko'chirish, nusxalash, savatga o'chirish, ochish."""

from __future__ import annotations

import ctypes
import html
import os
import re
import shutil
import time
import uuid
from ctypes import wintypes
from datetime import date, datetime
from pathlib import Path
from typing import Annotated

from .base import Risk, ToolError, registry

# --------------------------------------------------------------------------- known folders

_KNOWN = {
    "downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "music": "4BD8D571-6D19-48D3-BE97-422220080E43",
    "videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
}
_ALIASES = {
    "download": "downloads", "yuklamalar": "downloads", "yuklab olinganlar": "downloads", "загрузки": "downloads",
    "ish stoli": "desktop", "рабочий стол": "desktop",
    "document": "documents", "hujjatlar": "documents", "документы": "documents", "my documents": "documents",
    "rasmlar": "pictures", "изображения": "pictures", "photos": "pictures",
    "musiqa": "music", "музыка": "music", "videolar": "videos", "видео": "videos",
    "home": "~", "uy": "~",
}


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


_MAC_NAMES = {"videos": "Movies"}
_IS_WIN = os.name == "nt"


def known_folder(key: str) -> Path:
    if not _IS_WIN:  # macOS: ~/Downloads, ~/Desktop ... (videolar — ~/Movies)
        return Path.home() / _MAC_NAMES.get(key, key.capitalize())
    u = uuid.UUID(_KNOWN[key])
    g = _GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    p = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
            return Path(p.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(p)
    return Path.home() / key.capitalize()


def resolve_path(raw: str) -> Path:
    s = os.path.expandvars(raw.strip().strip('"').strip("'"))
    if not s:
        raise ToolError("Empty path")
    parts = s.replace("\\", "/").split("/")
    head = parts[0].lower().strip()
    key = _ALIASES.get(head, head)
    if key == "~":
        base = Path.home()
        return base.joinpath(*parts[1:])
    if key in _KNOWN:
        return known_folder(key).joinpath(*[p for p in parts[1:] if p])
    p = Path(os.path.expanduser(s))
    p = p if p.is_absolute() else Path.home() / p
    return _relocate(p)


_KNOWN_NAMES = {"documents": "documents", "downloads": "downloads", "desktop": "desktop", "pictures": "pictures",
                "music": "music", "videos": "videos", "документы": "documents", "загрузки": "downloads",
                "рабочий стол": "desktop", "изображения": "pictures", "музыка": "music", "видео": "videos"}


def _relocate(p: Path) -> Path:
    """C:/Users/<siz>/Documents/... yo'q bo'lsa — papka boshqa diskka ko'chirilgan bo'lishi mumkin
    (logda: Documents D:/cloud2-files/Documents da). Shunda haqiqiy known-folder yo'liga almashtiriladi."""
    if p.exists():
        return p
    try:
        rel = p.relative_to(Path.home())
    except ValueError:
        return p
    if not rel.parts:
        return p
    key = _KNOWN_NAMES.get(rel.parts[0].lower())
    if key is None:
        return p
    real = known_folder(key).joinpath(*rel.parts[1:])
    return real if real.exists() or real.parent.exists() else p


def _info(p: Path) -> dict:
    st = p.stat()
    d = {"name": p.name, "path": str(p), "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")}
    if p.is_dir():
        d["is_folder"] = True
    else:
        d["size_kb"] = round(st.st_size / 1024, 1)
    return d


def _date(s: str | None, end: bool = False) -> float | None:
    if not s:
        return None
    d = date.fromisoformat(s.strip()[:10])
    t = datetime.combine(d, datetime.max.time() if end else datetime.min.time())
    return t.timestamp()


# --------------------------------------------------------------------------- tools

@registry.tool()
def list_folder(path: Annotated[str, "Folder path or known name: Downloads, Desktop, Documents, Pictures, Music, Videos"],
                limit: int = 40) -> dict:
    """List a folder's contents, newest first."""
    p = resolve_path(path)
    if not p.is_dir():
        raise ToolError(f"Not a folder: {p}")
    items = []
    for e in os.scandir(p):
        try:
            items.append(_info(Path(e.path)))
        except OSError:
            continue
    items.sort(key=lambda x: x["modified"], reverse=True)
    return {"folder": str(p), "total": len(items), "items": items[:max(1, min(limit, 200))]}


@registry.tool(timeout=90)
def find_files(
    folder: Annotated[str, "Where to search: path or Downloads/Desktop/Documents/..."],
    name_contains: Annotated[str | None, "Part of the file name (case-insensitive)"] = None,
    extensions: Annotated[list[str] | None, "e.g. ['pdf'] or ['jpg','png']"] = None,
    modified_after: Annotated[str | None, "ISO date YYYY-MM-DD, inclusive"] = None,
    modified_before: Annotated[str | None, "ISO date YYYY-MM-DD, inclusive"] = None,
    recursive: bool = False,
    include_folders: bool = False,
    limit: int = 100,
) -> dict:
    """Find files by name, extension and modification date. For 'yesterday' set both dates to yesterday."""
    root = resolve_path(folder)
    if not root.is_dir():
        raise ToolError(f"Not a folder: {root}")
    exts = {e.lower().lstrip(".") for e in (extensions or [])}
    after, before = _date(modified_after), _date(modified_before, end=True)
    needle = name_contains.lower() if name_contains else None
    found, scanned = [], 0
    walker = os.walk(root) if recursive else [(str(root), [], [])]
    for dirpath, dirnames, _ in walker:
        try:
            entries = list(os.scandir(dirpath))
        except OSError:
            continue
        for e in entries:
            scanned += 1
            if scanned > 50000:
                break
            try:
                is_dir = e.is_dir()
                if is_dir and not include_folders:
                    continue
                if exts and (is_dir or Path(e.name).suffix.lower().lstrip(".") not in exts):
                    continue
                if needle and needle not in e.name.lower():
                    continue
                mt = e.stat().st_mtime
                if (after and mt < after) or (before and mt > before):
                    continue
                found.append(Path(e.path))
            except OSError:
                continue
        dirnames[:] = [d for d in dirnames if not d.startswith((".", "$")) and d != "node_modules"]
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    lim = max(1, min(limit, 300))
    return {"folder": str(root), "total": len(found), "files": [_info(p) for p in found[:lim]],
            "truncated": len(found) > lim}


def _unique(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suf, i = dest.stem, dest.suffix, 1
    while True:
        cand = dest.with_name(f"{stem} ({i}){suf}")
        if not cand.exists():
            return cand
        i += 1


def _transfer(paths: list[str], destination: str, op) -> dict:
    dest = resolve_path(destination)
    dest.mkdir(parents=True, exist_ok=True)
    done, errors = [], []
    for raw in paths:
        src = resolve_path(raw)
        if not src.exists():
            errors.append({"path": str(src), "error": "not found"})
            continue
        target = _unique(dest / src.name)
        try:
            op(str(src), str(target))
            done.append(str(target))
        except OSError as e:
            errors.append({"path": str(src), "error": str(e)})
    verified = all(Path(p).exists() for p in done)
    return {"ok": not errors, "destination": str(dest), "count": len(done), "results": done[:50],
            "errors": errors[:20], "verified": verified}


@registry.tool(risk=Risk.CONFIRM, confirm_if=lambda a: len(a.get("paths") or []) > 25,
               confirm=lambda a: f"{len(a.get('paths') or [])} ta faylni '{a.get('destination')}' ga ko'chirish",
               timeout=300)
def move_files(paths: Annotated[list[str], "Full paths of files/folders to move"],
               destination: Annotated[str, "Destination folder (created if missing)"]) -> dict:
    """Move files or folders into a folder. Name clashes get ' (1)' suffix."""
    return _transfer(paths, destination, shutil.move)


@registry.tool(timeout=300)
def copy_files(paths: Annotated[list[str], "Full paths of files/folders to copy"],
               destination: Annotated[str, "Destination folder (created if missing)"]) -> dict:
    """Copy files or folders into a folder."""
    def op(s, d):
        (shutil.copytree if Path(s).is_dir() else shutil.copy2)(s, d)
    return _transfer(paths, destination, op)


@registry.tool()
def create_folder(path: str) -> dict:
    """Create a folder (and parents)."""
    p = resolve_path(path)
    p.mkdir(parents=True, exist_ok=True)
    return {"folder": str(p), "verified": p.is_dir()}


@registry.tool()
def rename_path(path: str, new_name: Annotated[str, "New file/folder name only, not a path"]) -> dict:
    """Rename a file or folder (stays in the same folder)."""
    src = resolve_path(path)
    if not src.exists():
        raise ToolError(f"Not found: {src}")
    if any(c in new_name for c in '\\/:*?"<>|'):
        raise ToolError("new_name must be a plain name")
    dst = src.with_name(new_name)
    if dst.exists():
        raise ToolError(f"Already exists: {dst}")
    src.rename(dst)
    return {"renamed_to": str(dst), "verified": dst.exists()}


def _del_text(a: dict) -> str:
    ps = a.get("paths") or []
    names = ", ".join(Path(p).name for p in ps[:5]) + (f" va yana {len(ps) - 5} ta" if len(ps) > 5 else "")
    return f"{len(ps)} ta fayl/papkani savatga (Recycle Bin) o'chirish: {names}"


@registry.tool(risk=Risk.CONFIRM, confirm=_del_text, timeout=120)
def delete_files(paths: Annotated[list[str], "Full paths of files/folders to delete"]) -> dict:
    """Delete files/folders to the Recycle Bin (recoverable). Always asks the user to confirm."""
    from send2trash import send2trash

    done, errors = [], []
    for raw in paths:
        p = resolve_path(raw)
        if not p.exists():
            errors.append({"path": str(p), "error": "not found"})
            continue
        try:
            send2trash(str(p))
            done.append(str(p))
        except OSError as e:
            errors.append({"path": str(p), "error": str(e)})
    return {"ok": not errors, "deleted_to_recycle_bin": len(done), "errors": errors,
            "verified": all(not Path(p).exists() for p in done)}


@registry.tool()
def open_path(path: Annotated[str, "File or folder to open with its default app (folders open in Explorer/Finder)"]) -> dict:
    """Open a file with its default program, or a folder in File Explorer (Finder on macOS)."""
    p = resolve_path(path)
    if not p.exists():
        raise ToolError(f"Not found: {p}")
    from ..osinfo import open_default

    open_default(str(p))
    return {"opened": str(p)}


@registry.tool()
def copy_files_to_clipboard(paths: Annotated[list[str], "Full paths of files to copy (like Ctrl+C in Explorer)"]) -> dict:
    """Put FILES on the clipboard exactly like Ctrl+C in File Explorer. Then press_keys ctrl+v in a chat's
    message field (Telegram, WhatsApp, email...) attaches the files. Use this to SEND A FILE to someone -
    never type the file path as message text."""
    import struct

    files = [resolve_path(x) for x in paths or []]
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        raise ToolError(f"Not found: {', '.join(missing)}")
    if not files:
        raise ToolError("No files given")
    if os.name != "nt":
        return _mac_copy_files(files)
    import win32clipboard as cb
    names = "\0".join(str(f.resolve()) for f in files) + "\0\0"
    # DROPFILES: pFiles(=20), pt(0,0), fNC=0, fWide=1 — keyin UTF-16 yo'llar
    data = struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le")
    effect = struct.pack("<I", 1)                      # DROPEFFECT_COPY (ko'chirish emas)
    cb.OpenClipboard()
    try:
        cb.EmptyClipboard()
        cb.SetClipboardData(cb.CF_HDROP, data)
        cb.SetClipboardData(cb.RegisterClipboardFormat("Preferred DropEffect"), effect)
    finally:
        cb.CloseClipboard()
    return {"copied": [str(f) for f in files], "next": "Open the chat, click its message field, then press_keys "
            "ctrl+v; the app shows a send dialog - press_keys enter to send. Verify with read_screen_text."}


def _mac_copy_files(files: list[Path]) -> dict:
    """macOS: Finder'dagi Cmd+C kabi — fayl URL'lari NSPasteboard'ga."""
    from AppKit import NSPasteboard
    from Foundation import NSURL

    pb = NSPasteboard.generalPasteboard()
    pb.clearContents()
    if not pb.writeObjects_([NSURL.fileURLWithPath_(str(f.resolve())) for f in files]):
        raise ToolError("Could not put the files on the clipboard")
    return {"copied": [str(f) for f in files], "next": "Open the chat, click its message field, then press_keys "
            "cmd+v; the app shows a send dialog - press_keys enter to send. Verify with read_screen_text."}


@registry.tool()
def read_text_file(path: str, max_chars: int = 4000) -> dict:
    """Read a text file (txt, md, csv, json, code). Not for binary files like PDF/DOCX."""
    p = resolve_path(path)
    if not p.is_file():
        raise ToolError(f"Not a file: {p}")
    if p.stat().st_size > 20 * 2**20:
        raise ToolError("File too large")
    raw = p.read_bytes()
    if b"\x00" in raw[:4096]:
        raise ToolError("Binary file; cannot read as text")
    for enc in ("utf-8-sig", "cp1251"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        txt = raw.decode("utf-8", "replace")
    lim = max(200, min(max_chars, 20000))
    return {"path": str(p), "content": txt[:lim], "truncated": len(txt) > lim, "total_chars": len(txt)}

# --------------------------------------------------------------------------- Word hujjatini tahrirlash

_W_PARA = re.compile(r"<w:p[ >].*?</w:p>", re.DOTALL)
_W_T = re.compile(r"(<w:t(?:\s[^>]*)?>)(.*?)(</w:t>)", re.DOTALL)


def _docx_replace_xml(xml: str, pairs: list[tuple[str, str]]) -> tuple[str, int]:
    """Har paragrafda matn bo'laklarga (run) bo'lingan bo'lishi mumkin ("E.A." + "Xoshimov"): paragraf matni
    birlashtirib qidiriladi; topilsa yangi matn birinchi bo'lakka yoziladi (uning formati qoladi), qolganlari
    bo'shatiladi. Topilmagan paragraflarga tegilmaydi."""
    count = 0

    def para(m: re.Match) -> str:
        nonlocal count
        p = m.group(0)
        parts = list(_W_T.finditer(p))
        if not parts:
            return p
        text = "".join(html.unescape(x.group(2)) for x in parts)
        new = text
        for a, b in pairs:
            if a and a in new:
                count += new.count(a)
                new = new.replace(a, b)
        if new == text:
            return p
        out, last = [], 0
        for i, x in enumerate(parts):
            out.append(p[last:x.start()])
            open_tag = x.group(1)
            if i == 0 and "xml:space" not in open_tag:
                open_tag = open_tag[:-1] + ' xml:space="preserve">'
            body = html.escape(new, quote=False) if i == 0 else ""
            out.append(f"{open_tag}{body}{x.group(3)}")
            last = x.end()
        out.append(p[last:])
        return "".join(out)

    return _W_PARA.sub(para, xml), count


def _edit_text(a: dict) -> str:
    rep = a.get("replacements") or []
    lines = "\n".join(f"    '{r.get('find', '')}' -> '{r.get('replace', '')}'" for r in rep[:8])
    return f"Hujjatni o'zgartirish: {Path(str(a.get('path', ''))).name}\n{lines}"


@registry.tool(risk=Risk.CONFIRM, confirm=_edit_text, timeout=60)
def edit_document(
    path: Annotated[str, "Word file (.docx)"],
    replacements: Annotated[list[dict], "List of {\"find\": \"old text\", \"replace\": \"new text\"}"],
) -> dict:
    """Replace text inside a Word .docx file directly (Word is not opened, so nothing hangs). Keeps a backup
    copy. Check the result with read_document. Old .doc files: open them in Word and use the UI instead."""
    import shutil
    import tempfile
    import zipfile

    p = resolve_path(path)
    if not p.is_file():
        raise ToolError(f"Not a file: {p}")
    if p.suffix.lower() not in (".docx", ".docm", ".dotx"):
        raise ToolError("Only .docx files can be edited this way")
    pairs = [(str(r.get("find") or ""), str(r.get("replace") or "")) for r in replacements or []]
    pairs = [(a, b) for a, b in pairs if a]
    if not pairs:
        raise ToolError("Nothing to replace")
    total = 0
    with zipfile.ZipFile(p) as zin:
        items = [(i, zin.read(i.filename)) for i in zin.infolist()]
    out_items = []
    for info, data in items:
        if re.match(r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$", info.filename):
            xml, n = _docx_replace_xml(data.decode("utf-8"), pairs)
            total += n
            data = xml.encode("utf-8")
        out_items.append((info, data))
    if total == 0:
        return {"ok": False, "error": "Text not found in the document (check spelling, spaces and apostrophes)",
                "path": str(p)}
    backup_dir = Path(tempfile.gettempdir()) / "yordamchi-backups"
    backup_dir.mkdir(exist_ok=True)
    backup = backup_dir / f"{int(time.time())}_{p.name}"
    shutil.copy2(p, backup)
    tmp = p.with_name(p.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for info, data in out_items:
                zout.writestr(info, data)
        os.replace(tmp, p)
    except PermissionError as e:
        tmp.unlink(missing_ok=True)
        raise ToolError("The file is open in another program (Word?) - close it and try again") from e
    return {"path": str(p), "replaced": total, "backup": str(backup)}

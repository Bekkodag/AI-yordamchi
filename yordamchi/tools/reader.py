"""O'qish: hujjatlar (Word, PDF, Excel, PowerPoint, matn), rasmlar va ekran (OCR), veb-sahifalar va yangiliklar.

Faylni "ochib berish" emas — ichidagi matnni olib, yordamchi o'zi o'qib beradi yoki mazmunini aytadi.

OCR: Windows'ning o'z matn tanish tizimi (Windows.Media.Ocr) — model yuklanmaydi, internet kerak emas,
bo'sh turganda resurs yemaydi (bitta sahifa ~10-40 ms). Til: o'rnatilgan OCR tillari (odatda en-US, ru);
ikkalasi bilan o'qib, yozuvga (lotin/kirill) qarab yaxshirog'i olinadi.

Uzun matn bo'laklab o'qiladi: natijada `next_offset` bo'lsa, davomini o'sha qiymat bilan so'rash mumkin.
Ajratilgan matn xotirada saqlanadi (fayl o'zgarmaguncha), shuning uchun davomini o'qish OCR'ni takrorlamaydi.
"""

from __future__ import annotations

import asyncio
import html
import io
import re
import sys
import threading
import zipfile
from collections import OrderedDict
from html.parser import HTMLParser
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET

from .base import ToolError, registry
from .files import resolve_path

MAX_FILE = 200 * 2**20
CHUNK = 4000                     # bir chaqiruvda modelga beriladigan matn (agent tarixida 5000 gacha saqlanadi)
OCR_PAGES = 15                   # skanerlangan PDF'da bir chaqiruvda OCR qilinadigan sahifalar
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".log", ".ini", ".cfg", ".yaml", ".yml", ".xml", ".py", ".js",
            ".ts", ".html", ".htm", ".css", ".sql", ".bat", ".ps1", ".sh", ".srt", ".vtt", ".rtf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".heic"}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36")


# --------------------------------------------------------------------------- matnni tozalash

# kun.uz va boshqalar "yangi lotin" harflarini ishlatadi (ç ş ğ ö) — TTS va model odatiy yozuvni yaxshi biladi
_NEW_LATIN = str.maketrans({"ç": "ch", "Ç": "Ch", "ş": "sh", "Ş": "Sh", "ğ": "g'", "Ğ": "G'", "ö": "o'", "Ö": "O'",
                            "ı": "i"})


def normalize_uz(text: str) -> str:
    if not text or not re.search(r"[çÇşŞğĞöÖ]", text):
        return text
    return text.translate(_NEW_LATIN)


# --------------------------------------------------------------------------- OCR

def _run_async(coro_fn, *args):
    """WinRT chaqiruvlari o'z oqimida: tool oqimi COM STA bo'lishi mumkin, u yerda asyncio + WinRT osilib qoladi."""
    box: dict = {}

    def target():
        try:
            box["v"] = asyncio.run(coro_fn(*args))
        except BaseException as e:  # noqa: BLE001
            box["e"] = e

    t = threading.Thread(target=target, daemon=True, name="ocr")
    t.start()
    t.join(60)
    if t.is_alive():
        raise ToolError("OCR timed out")
    if "e" in box:
        raise box["e"]
    return box["v"]


def ocr_languages() -> list[str]:
    try:
        from winrt.windows.media.ocr import OcrEngine
    except ImportError:
        return []
    return [lang.language_tag for lang in OcrEngine.available_recognizer_languages]


_CYR = re.compile(r"[А-Яа-яЁёЎўҚқҒғҲҳ]")
_LAT = re.compile(r"[A-Za-z]")


def _prepare_png(img) -> bytes:
    """OCR uchun: juda katta rasmni kichraytiradi, mayda matnni kattalashtiradi (aniqlik oshadi)."""
    from PIL import Image

    img = img.convert("RGB")
    w, h = img.size
    longest = max(w, h)
    if longest > 4000:
        k = 4000 / longest
        img = img.resize((int(w * k), int(h * k)), Image.LANCZOS)
    elif longest < 1200:
        k = min(3.0, 1600 / longest)
        img = img.resize((int(w * k), int(h * k)), Image.LANCZOS)
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


async def _ocr_png_async(png: bytes, langs: list[str]) -> dict[str, str]:
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    stream = InMemoryRandomAccessStream()
    w = DataWriter(stream)
    w.write_bytes(png)
    await w.store_async()
    stream.seek(0)
    bmp = await (await BitmapDecoder.create_async(stream)).get_software_bitmap_async()
    out = {}
    for tag in langs:
        eng = OcrEngine.try_create_from_language(Language(tag))
        if eng is None:
            continue
        res = await eng.recognize_async(bmp)
        out[tag] = "\n".join(line.text for line in res.lines)
    return out


def _vision_ocr(png: bytes, lang: str) -> str:
    """macOS: Apple Vision (VNRecognizeTextRequest) — tizimning o'zida, internet va model yuklash kerak emas."""
    import Quartz
    import Vision
    from Foundation import NSData

    src = Quartz.CGImageSourceCreateWithData(NSData.dataWithBytes_length_(png, len(png)), None)
    cg = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None) if src else None
    if cg is None:
        raise ToolError("Could not decode the image for OCR")
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)
    req.setRecognitionLanguages_([lang])
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise ToolError(f"Vision OCR failed: {err}")
    lines = []
    for obs in req.results() or []:
        cand = obs.topCandidates_(1)
        if cand:
            lines.append(str(cand[0].string()))
    return "\n".join(lines)


def _ocr_results(img) -> dict[str, str]:
    if sys.platform == "darwin":
        png = _prepare_png(img)
        out = {}
        for tag in ("ru-RU", "en-US"):  # ru — eski macOS'da bo'lmasligi mumkin
            try:
                out[tag] = _vision_ocr(png, tag)
            except ToolError:
                if tag == "en-US":
                    raise
        return out
    langs = ocr_languages()
    if not langs:
        raise ToolError("Windows OCR is not available (install winrt packages: pip install -e .)")
    use = [t for t in ("ru", "en-US", "en-GB") if t in langs] or langs[:2]
    return _run_async(_ocr_png_async, _prepare_png(img), use[:2])


def ocr_image(img) -> str:
    """PIL rasmidagi matn. Lotin va kirill uchun eng yaxshi natija tanlanadi."""
    res = _ocr_results(img)
    if not res:
        return ""
    ru = next((v for k, v in res.items() if k.startswith("ru")), None)
    en = next((v for k, v in res.items() if k.startswith("en")), None)
    if ru is not None and len(_CYR.findall(ru)) > len(_LAT.findall(ru)):
        text = ru                     # kirill matn
    else:
        text = en if en is not None else (ru or "")
    # ru modeli lotin "O'" ni ba'zan "0'" deb o'qiydi
    return re.sub(r"(?<![\w])0(?=['ʻ’])", "O", text)


# --------------------------------------------------------------------------- formats

def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _xml_text(data: bytes, para_tags: set[str], text_tag: str, extra: dict[str, str] | None = None) -> str:
    """OOXML/ODF XML'dan paragraflar bo'yicha matn."""
    extra = extra or {}
    out: list[str] = []
    cur: list[str] = []
    for ev, el in ET.iterparse(io.BytesIO(data), events=("start", "end")):
        tag = el.tag.rsplit("}", 1)[-1]
        if ev == "end" and tag == text_tag and el.text:
            cur.append(el.text)
        elif ev == "start" and tag in extra:
            cur.append(extra[tag])
        elif ev == "end" and tag in para_tags:
            line = "".join(cur).strip()
            if line:
                out.append(line)
            cur = []
    if cur and "".join(cur).strip():
        out.append("".join(cur).strip())
    return "\n".join(out)


def _docx(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        parts = ["word/document.xml"] + sorted(n for n in z.namelist()
                                               if re.match(r"word/(footnotes|endnotes)\.xml$", n))
        texts = [_xml_text(z.read(n), {"p", "tc"}, "t", {"tab": "\t", "br": "\n"}) for n in parts if n in z.namelist()]
    return "\n\n".join(t for t in texts if t)


def _pptx(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
        out = []
        for i, n in enumerate(slides, 1):
            t = _xml_text(z.read(n), {"p"}, "t")
            if t:
                out.append(f"[Slayd {i}]\n{t}")
    return "\n\n".join(out)


def _xlsx(p: Path, max_rows: int = 400) -> str:
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        sheet_names = []
        if "xl/workbook.xml" in names:
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            sheet_names = [s.get("name") for s in wb.iter() if s.tag.endswith("}sheet")]
        sheets = sorted((n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                        key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
        out = []
        for idx, n in enumerate(sheets):
            rows = []
            for row in ET.fromstring(z.read(n)).iter():
                if not row.tag.endswith("}row"):
                    continue
                cells = []
                for c in row:
                    if not c.tag.endswith("}c"):
                        continue
                    v = next((x.text for x in c if x.tag.endswith("}v")), None)
                    if c.get("t") == "s" and v is not None and v.isdigit() and int(v) < len(shared):
                        v = shared[int(v)]
                    elif c.get("t") == "inlineStr":
                        v = "".join(t.text or "" for t in c.iter() if t.tag.endswith("}t"))
                    cells.append(v or "")
                if any(cells):
                    rows.append("\t".join(cells).rstrip())
                if len(rows) >= max_rows:
                    rows.append("...")
                    break
            title = sheet_names[idx] if idx < len(sheet_names) else f"Sheet{idx + 1}"
            out.append(f"[{title}]\n" + "\n".join(rows))
    return "\n\n".join(out)


def _odf(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        data = z.read("content.xml")
    out, cur = [], []
    for ev, el in ET.iterparse(io.BytesIO(data), events=("end",)):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("p", "h"):
            t = "".join(el.itertext()).strip()
            if t:
                out.append(t)
    return "\n".join(out or cur)


def _rtf(raw: str) -> str:
    t = re.sub(r"\\'([0-9a-f]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1251", "replace"), raw)
    t = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) % 65536), t)
    t = re.sub(r"\\par[d]?\b", "\n", t)
    t = re.sub(r"\{\\\*[^{}]*\}|\\[a-z]+-?\d* ?|[{}]", "", t)
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def _legacy(p: Path) -> str:
    """Eski .doc/.xls/.ppt: MS Office bo'lsa — u orqali (.doc); bo'lmasa yoki uddalay olmasa — LibreOffice
    yashirin konvertori bilan zamonaviy formatga o'tkazib o'qiladi (OnlyOffice/WPS'da tashqi konvertor yo'q)."""
    from ..office import convert_with_soffice, detect

    info = detect()
    ext = p.suffix.lower()
    if sys.platform == "darwin" and ext in (".doc", ".dot"):
        return _textutil(p)  # macOS'ning o'z konvertori, Office kerak emas
    if info["ms_office"] and ext in (".doc", ".dot", ".wps") and sys.platform == "win32":
        try:
            return _office_com(p)
        except ToolError:
            if not info["soffice"]:
                raise
    if info["soffice"]:
        to = {".xls": "xlsx", ".ppt": "pptx"}.get(ext, "docx")
        try:
            conv = convert_with_soffice(p, to)
        except Exception as e:  # noqa: BLE001
            raise ToolError(f"Could not convert {ext} with LibreOffice: {e}") from e
        return {"docx": _docx, "xlsx": _xlsx, "pptx": _pptx}[to](conv)
    return _office_com(p)


def _textutil(p: Path) -> str:
    import subprocess

    r = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(p)], capture_output=True, timeout=60)
    if r.returncode != 0:
        raise ToolError(f"textutil could not read {p.name}: {r.stderr.decode('utf-8', 'replace')[:200]}")
    return r.stdout.decode("utf-8", "replace")


def _office_com(p: Path) -> str:
    """Eski .doc/.ppt/.xls — o'rnatilgan MS Office orqali (bo'lsa)."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    ext = p.suffix.lower()
    try:
        if ext in (".doc", ".dot", ".wps"):
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            try:
                d = app.Documents.Open(str(p), ReadOnly=True, AddToRecentFiles=False, Visible=False)
                try:
                    return d.Content.Text
                finally:
                    d.Close(False)
            finally:
                app.Quit()
        raise ToolError(f"Old {ext} format: save it as a new Office format (docx/xlsx/pptx) to read it")
    except ToolError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ToolError(f"Cannot read {ext} (Microsoft Office needed): {e}") from e


def _pdf(p: Path, need_chars: int) -> tuple[str, dict]:
    """Matnli sahifalar — pypdf; matni yo'q (skaner) sahifalar — rasmga aylantirib OCR."""
    from pypdf import PdfReader

    reader = PdfReader(str(p))
    n = len(reader.pages)
    parts, ocr_done = [], 0
    pdfium_doc = None
    total = 0
    last_page = 0
    for i, page in enumerate(reader.pages):
        try:
            t = (page.extract_text() or "").strip()
        except Exception:  # noqa: BLE001
            t = ""
        if len(t) < 25 and ocr_done < OCR_PAGES:
            try:
                import pypdfium2 as pdfium

                if pdfium_doc is None:
                    pdfium_doc = pdfium.PdfDocument(str(p))
                img = pdfium_doc[i].render(scale=2.2).to_pil()
                t = ocr_image(img).strip() or t
                ocr_done += 1
            except ImportError:
                pass
        parts.append(f"[{i + 1}-sahifa]\n{t}" if t else f"[{i + 1}-sahifa: matn yo'q]")
        total += len(t)
        last_page = i + 1
        if total > need_chars and i + 1 < n:
            break
    if pdfium_doc is not None:
        pdfium_doc.close()
    return "\n\n".join(parts), {"pages": n, "pages_read": last_page, "ocr_pages": ocr_done}


_CACHE: OrderedDict[tuple, tuple[str, dict]] = OrderedDict()


def extract(p: Path, need_chars: int = CHUNK) -> tuple[str, dict]:
    st = p.stat()
    key = (str(p), st.st_mtime_ns, st.st_size)
    hit = _CACHE.get(key)
    if hit and (hit[1].get("pages_read", 0) >= hit[1].get("pages", 0) or len(hit[0]) >= need_chars):
        _CACHE.move_to_end(key)
        return hit
    ext = p.suffix.lower()
    meta: dict = {"format": ext.lstrip(".")}
    if st.st_size > MAX_FILE:
        raise ToolError("File too large")
    if ext in (".docx", ".docm", ".dotx"):
        text = _docx(p)
    elif ext in (".pptx", ".ppsx"):
        text = _pptx(p)
    elif ext in (".xlsx", ".xlsm"):
        text = _xlsx(p)
    elif ext in (".odt", ".ods", ".odp"):
        text = _odf(p)
    elif ext == ".pdf":
        text, m = _pdf(p, need_chars)
        meta.update(m)
    elif ext in IMAGE_EXT:
        from PIL import Image

        with Image.open(p) as img:
            text = ocr_image(img)
        meta["ocr"] = True
    elif ext in (".doc", ".dot", ".wps", ".xls", ".ppt"):
        text = _legacy(p)
    elif ext == ".rtf":
        text = _rtf(_decode(p.read_bytes()))
    elif ext in (".html", ".htm"):
        text = html_to_text(_decode(p.read_bytes()))["text"]
    else:
        raw = p.read_bytes()
        if b"\x00" in raw[:4096] and ext not in TEXT_EXT:
            raise ToolError(f"Unsupported file type: {ext or 'no extension'}")
        text = _decode(raw)
    text = normalize_uz(re.sub(r"[ \t]+\n", "\n", text).strip())
    _CACHE[key] = (text, meta)
    while len(_CACHE) > 12:
        _CACHE.popitem(last=False)
    return text, meta


def _chunk(text: str, offset: int, max_chars: int) -> tuple[str, int | None]:
    """Gap/qator chegarasida kesadi (o'qib berishda so'z o'rtasida uzilmasin)."""
    part = text[offset: offset + max_chars]
    end = offset + len(part)
    if end < len(text):
        cut = max(part.rfind("\n"), part.rfind(". "))
        if cut > max_chars * 0.6:
            part = part[: cut + 1]
            end = offset + cut + 1
        return part.strip(), end
    return part.strip(), None


@registry.tool(timeout=120)
def read_document(
    path: Annotated[str, "File path: Word, PDF (also scanned), Excel, PowerPoint, text, or an image (photo, scan)"],
    offset: Annotated[int, "Continue from this character (use next_offset from the previous result)"] = 0,
    max_chars: Annotated[int, "How much text to return (max 6000)"] = CHUNK,
) -> dict:
    """Read the TEXT inside a file so you can read it aloud, summarise it or answer questions about it.
    Works with docx, pdf (scanned pages via OCR), xlsx, pptx, odt, rtf, txt/md/csv and images (OCR).
    Use this - not open_path - whenever the user wants to know what a file says."""
    p = resolve_path(path)
    if not p.is_file():
        raise ToolError(f"Not a file: {p}")
    lim = max(500, min(int(max_chars or CHUNK), 6000))
    off = max(0, int(offset or 0))
    text, meta = extract(p, off + lim)
    if not text.strip():
        return {"path": str(p), "text": "", "note": "No readable text found in this file", **meta}
    part, nxt = _chunk(text, off, lim)
    if nxt is None and meta.get("pages_read", 0) < meta.get("pages", 0):   # PDF qolgan sahifalari hali o'qilmagan
        text, meta = extract(p, off + lim + CHUNK * 2)
        part, nxt = _chunk(text, off, lim)
    out = {"path": str(p), "text": part, "total_chars": len(text), **meta}
    if nxt is not None:
        out["next_offset"] = nxt
    return out


# --------------------------------------------------------------------------- screen

@registry.tool(timeout=60)
def read_screen_text(
    window: Annotated[str, "Window id or title; empty = the active window; 'screen' = the whole screen"] = "",
) -> dict:
    """Read all visible text from a window or the screen with OCR (works for any app, images, videos,
    remote desktops, PDFs in a viewer). Use when read_window_text returns little or nothing useful."""
    import mss
    from PIL import Image

    from .windows import resolve_window

    with mss.mss() as sct:
        if window.strip().lower() == "screen":
            mon = sct.monitors[0]
            box = {"left": mon["left"], "top": mon["top"], "width": mon["width"], "height": mon["height"]}
            label = "screen"
        else:
            from .windows import window_rect

            w = resolve_window(window or None)
            if w.minimized:
                raise ToolError("Window is minimized; focus it first")
            left, top, right, bottom = window_rect(w)
            box = {"left": left, "top": top, "width": max(1, right - left), "height": max(1, bottom - top)}
            label = w.title
        shot = sct.grab(box)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    text = ocr_image(img)
    return {"window": label, "text": text[:6000], "truncated": len(text) > 6000, "ocr": True}


# --------------------------------------------------------------------------- web

_SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "button", "select",
         "iframe", "template", "figure"}
_BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre", "td", "dd", "dt", "div", "section", "article",
          "br", "tr"}


class _Html(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.stack: list[str] = []
        self.blocks: list[tuple[str, str, int]] = []     # (tag, text, in_main)
        self.cur: list[str] = []
        self.cur_tag = "p"
        self.main_depth = 0
        self.title = ""
        self._in_title = False
        self.links: list[tuple[str, str]] = []
        self._a: list | None = None
        self.feeds: list[str] = []

    def flush(self) -> None:
        t = " ".join("".join(self.cur).split())
        if t:
            self.blocks.append((self.cur_tag, t, 1 if self.main_depth else 0))
        self.cur = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        typ = (a.get("type") or "").lower()
        if tag == "link" and ("rss" in typ or "atom" in typ) and a.get("href"):
            self.feeds.append(a["href"])
        if tag == "title":
            self._in_title = True
        if tag in _SKIP or (a.get("aria-hidden") == "true") or "display:none" in (a.get("style") or "").replace(" ", ""):
            if tag not in ("br",):
                self.skip += 1
                self.stack.append("§" + tag)
            return
        if tag in ("article", "main") or a.get("role") == "main":
            self.main_depth += 1
            self.stack.append("main:" + tag)
        if tag in _BLOCK:
            self.flush()
            self.cur_tag = tag if tag in ("h1", "h2", "h3", "h4", "li") else "p"
        if tag == "a" and not self.skip:
            self._a = [a.get("href") or "", []]

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if self.stack and self.stack[-1] == "§" + tag:
            self.stack.pop()
            self.skip -= 1
            return
        if self.stack and self.stack[-1] == "main:" + tag:
            self.stack.pop()
            self.flush()
            self.main_depth -= 1
        if tag == "a" and self._a is not None:
            t = " ".join("".join(self._a[1]).split())
            if t:
                self.links.append((self._a[0], t))
            self._a = None
        if tag in _BLOCK:
            self.flush()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self.skip:
            return
        self.cur.append(data)
        if self._a is not None:
            self._a[1].append(data)


def html_to_text(page: str) -> dict:
    """Asosiy matn: <article>/<main> bo'lsa faqat o'shandan; menyu, reklama, footer tashlanadi."""
    h = _Html()
    try:
        h.feed(page)
        h.close()
    except Exception:  # noqa: BLE001 — buzilgan HTML: borini olamiz
        pass
    h.flush()
    main = [b for b in h.blocks if b[2]]
    blocks = main if sum(len(b[1]) for b in main) > 400 else h.blocks
    lines, seen = [], set()
    for tag, t, _ in blocks:
        if len(t) < 3 or t in seen:
            continue
        if tag in ("p", "li") and len(t) < 40 and not t.endswith((".", "!", "?", ":")):
            continue                              # menyu tugmalari, sanalar, "Batafsil", "Loading…"
        seen.add(t)
        lines.append(("## " if tag in ("h1", "h2") else "") + t)
    return {"title": html.unescape(" ".join(h.title.split())), "text": "\n".join(lines), "links": h.links,
            "feeds": h.feeds}


def _headlines(links: list[tuple[str, str]], base: str) -> list[dict]:
    host = urlparse(base).netloc
    out, seen = [], set()
    for href, t in links:
        if not (25 <= len(t) <= 220) or t in seen or len(t.split()) < 4:
            continue
        u = urljoin(base, href)
        if urlparse(u).netloc != host or urlparse(u).path.strip("/") == "":
            continue
        seen.add(t)
        out.append({"title": t, "url": u})
    return out


def _rss(xml: bytes, limit: int) -> list[dict]:
    root = ET.fromstring(xml)
    items = []
    for it in root.iter():
        tag = it.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        get = {c.tag.rsplit("}", 1)[-1]: c for c in it}
        title = (get.get("title").text if get.get("title") is not None else "") or ""
        # ElementTree: bolasiz element "yolg'on" bo'ladi — `or` emas, `is None` bilan tanlaymiz
        desc_el = next((get[k] for k in ("description", "summary", "content") if get.get(k) is not None), None)
        desc = html_to_text(desc_el.text or "")["text"] if desc_el is not None and desc_el.text else ""
        link_el = get.get("link")
        link = (link_el.text or link_el.get("href") or "") if link_el is not None else ""
        date_el = next((get[k] for k in ("pubDate", "published", "updated") if get.get(k) is not None), None)
        items.append({"title": normalize_uz(" ".join(title.split())), "summary": normalize_uz(desc[:300]),
                      "url": link.strip(),
                      "date": (date_el.text or "").strip() if date_el is not None else ""})
        if len(items) >= limit:
            break
    return items


def _fetch(url: str):
    import httpx

    r = httpx.get(url, headers={"User-Agent": UA, "Accept-Language": "uz,ru;q=0.8,en;q=0.6"}, timeout=15,
                  follow_redirects=True)
    r.raise_for_status()
    return r


_FEED_GUESS = ("/rss", "/feed", "/rss.xml", "/feed.xml", "/news/rss", "/uz/rss", "/rss/news")


@registry.tool(timeout=45)
def read_web_page(
    url: Annotated[str, "Page address; empty = the page open in the current browser tab"] = "",
    mode: Annotated[Literal["auto", "article", "headlines"],
                    "headlines = list of latest news/articles on a site; article = the main text of one page"] = "auto",
    offset: Annotated[int, "Continue a long article from next_offset"] = 0,
) -> dict:
    """Read a web page's real content (news headlines with summaries, or the full article text), so you can
    read it aloud or summarise it. Much better than read_window_text for websites. For "bugungi yangiliklar"
    use mode=headlines on a news site (kun.uz, daryo.uz, gazeta.uz ...)."""
    if not url.strip():
        from .browser import get_browser_url

        url = get_browser_url()["url"]
    u = url.strip()
    if not re.match(r"^https?://", u, re.IGNORECASE):
        u = "https://" + u
    if urlparse(u).scheme not in ("http", "https"):
        raise ToolError("Only http/https pages")
    try:
        r = _fetch(u)
    except Exception as e:  # noqa: BLE001
        raise ToolError(f"Could not load the page: {e}") from e
    ctype = r.headers.get("content-type", "")
    if "xml" in ctype and (b"<rss" in r.content[:2000] or b"<feed" in r.content[:2000]):
        return {"url": str(r.url), "mode": "headlines", "items": _rss(r.content, 15)}
    page = html_to_text(r.text)
    is_home = urlparse(str(r.url)).path.strip("/") in ("", "uz", "ru", "en", "oz", "news")
    if mode == "headlines" or (mode == "auto" and is_home):
        feeds = [urljoin(str(r.url), f) for f in page["feeds"]]
        feeds += [urljoin(str(r.url), g) for g in _FEED_GUESS if not feeds]
        for f in feeds[:4]:
            try:
                fr = _fetch(f)
                if b"<rss" in fr.content[:3000] or b"<feed" in fr.content[:3000]:
                    items = _rss(fr.content, 15)
                    if items:
                        return {"url": str(r.url), "title": page["title"], "mode": "headlines", "source": "rss",
                                "items": items}
            except Exception:  # noqa: BLE001
                continue
        heads = [dict(h, title=normalize_uz(h["title"])) for h in _headlines(page["links"], str(r.url))]
        if heads:
            return {"url": str(r.url), "title": page["title"], "mode": "headlines", "items": heads[:20]}
    body = normalize_uz(page["text"])
    part, nxt = _chunk(body, max(0, int(offset or 0)), CHUNK)
    out = {"url": str(r.url), "title": normalize_uz(page["title"]), "mode": "article", "text": part,
           "total_chars": len(body)}
    if nxt is not None:
        out["next_offset"] = nxt
    if not part:
        out["note"] = "The page has almost no text in its HTML (built by JavaScript). Use read_screen_text."
    return out

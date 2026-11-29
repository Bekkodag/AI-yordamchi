"""Hujjat, rasm (OCR) va veb-sahifa o'qish."""

from __future__ import annotations

import zipfile

import pytest

from yordamchi.tools.reader import (_chunk, _headlines, _rss, html_to_text, normalize_uz, ocr_languages,
                                    read_document)

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def _docx(path, paras):
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paras)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>')


def test_docx_text(tmp_path):
    p = tmp_path / "xat.docx"
    _docx(p, ["Hurmatli Bek aka!", "Ertaga soat 10:00 da yig'ilish bo'ladi."])
    r = read_document(str(p))
    assert r["text"] == "Hurmatli Bek aka!\nErtaga soat 10:00 da yig'ilish bo'ladi." and r["format"] == "docx"


def test_long_document_is_read_in_chunks(tmp_path):
    p = tmp_path / "uzun.docx"
    _docx(p, [f"{i}-gap. Bu matn bo'laklab o'qiladi." for i in range(400)])
    first = read_document(str(p), max_chars=1000)
    assert "next_offset" in first and first["text"].endswith(".")          # gap o'rtasida uzilmaydi
    second = read_document(str(p), offset=first["next_offset"], max_chars=1000)
    assert second["text"] and second["text"] not in first["text"]


def test_xlsx_and_pptx(tmp_path):
    x = tmp_path / "jadval.xlsx"
    with zipfile.ZipFile(x, "w") as z:
        ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}><si><t>Ism</t></si><si><t>Ali</t></si></sst>")
        z.writestr("xl/workbook.xml", f'<workbook {ns}><sheets><sheet name="Ro\'yxat"/></sheets></workbook>')
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData><row><c t="s"><v>0</v></c><c><v>5</v></c>'
                                                f'</row><row><c t="s"><v>1</v></c><c><v>7</v></c></row></sheetData></worksheet>')
    assert read_document(str(x))["text"] == "[Ro'yxat]\nIsm\t5\nAli\t7"
    pp = tmp_path / "taqdimot.pptx"
    with zipfile.ZipFile(pp, "w") as z:
        for i, t in ((2, "Ikkinchi"), (1, "Birinchi")):
            z.writestr(f"ppt/slides/slide{i}.xml", f"<p:sld xmlns:p='x' {A}><a:p><a:r><a:t>{t}</a:t></a:r></a:p></p:sld>")
    assert read_document(str(pp))["text"] == "[Slayd 1]\nBirinchi\n\n[Slayd 2]\nIkkinchi"


def test_new_latin_letters_are_normalised():
    assert normalize_uz("Toşkentda çaqirib, oğir, öziga") == "Toshkentda chaqirib, og'ir, o'ziga"


def test_article_text_skips_menus_and_scripts():
    page = """<html><head><title>Yangilik</title><script>var x=1</script></head><body>
      <nav><a href="/">Bosh sahifa</a><a href="/sport">Sport</a></nav>
      <article><h1>Toshkentda yomg'ir</h1><p>Ertaga Toshkentda kuchli yomg'ir yog'ishi kutilmoqda, deb xabar berdi
      gidrometeorologiya xizmati.</p><p>Batafsil</p></article><footer>© 2026</footer></body></html>"""
    r = html_to_text(page)
    assert r["title"] == "Yangilik"
    assert "## Toshkentda yomg'ir" in r["text"] and "kuchli yomg'ir" in r["text"]
    assert "Bosh sahifa" not in r["text"] and "var x" not in r["text"] and "Batafsil" not in r["text"]


def test_rss_and_headlines():
    xml = b"""<rss><channel><item><title>Sindorov g'alaba qozondi</title><link>https://x.uz/1</link>
      <description>&lt;p&gt;Shaxmat bo'yicha jahon chempionati.&lt;/p&gt;</description></item></channel></rss>"""
    assert _rss(xml, 5) == [{"title": "Sindorov g'alaba qozondi", "summary": "Shaxmat bo'yicha jahon chempionati.",
                             "url": "https://x.uz/1", "date": ""}]
    links = [("/news/1", "Toshkentda yangi metro bekati ochildi bugun"), ("/", "Bosh sahifa"),
             ("https://boshqa.uz/a", "Boshqa saytdagi juda uzun sarlavha matni bor")]
    assert _headlines(links, "https://x.uz/") == [{"title": "Toshkentda yangi metro bekati ochildi bugun",
                                                   "url": "https://x.uz/news/1"}]


def test_chunk_cuts_at_sentence():
    part, nxt = _chunk("Birinchi gap. Ikkinchi gap. Uchinchi gap.", 0, 30)
    assert part == "Birinchi gap. Ikkinchi gap." and nxt == 27
    assert _chunk("Birinchi gap. Ikkinchi gap. Uchinchi gap.", nxt, 30) == ("Uchinchi gap.", None)


needs_ocr = pytest.mark.skipif(not ocr_languages(), reason="Windows OCR not available")


def _text_image(text, size=(900, 120)):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", size, "white")
    ImageDraw.Draw(img).text((20, 35), text, fill="black", font=ImageFont.truetype("arial.ttf", 30))
    return img


@needs_ocr
def test_image_ocr_latin_and_cyrillic(tmp_path):
    p = tmp_path / "rasm.png"
    _text_image("Ertaga soat o'nda yig'ilish bo'ladi").save(p)
    r = read_document(str(p))
    assert r["ocr"] and "yig'ilish" in r["text"] and "Ertaga" in r["text"]
    p2 = tmp_path / "kirill.png"
    _text_image("Тошкентда ҳаво иссиқ бўлади").save(p2)
    assert "Тошкентда" in read_document(str(p2))["text"]


@needs_ocr
def test_scanned_pdf_is_read_with_ocr(tmp_path):
    p = tmp_path / "skaner.pdf"
    _text_image("Shartnoma raqami 125 imzolandi", (1240, 300)).save(p, "PDF", resolution=150)
    r = read_document(str(p))
    assert r["format"] == "pdf" and r["ocr_pages"] == 1 and "Shartnoma" in r["text"] and "125" in r["text"]


def test_long_text_is_split_for_tts_at_sentences():
    from yordamchi.voice.speech import split_for_tts

    text = " ".join(f"Bu {i}-gap bo'lib, uni ovozda o'qiymiz." for i in range(60))
    parts = split_for_tts(text, 350)
    assert len(parts) > 3 and all(len(p) <= 350 for p in parts)
    assert " ".join(parts) == text and all(p.endswith(".") for p in parts)
    assert split_for_tts("Qisqa gap.") == ["Qisqa gap."]

"""30.11 loglaridagi xatolar: fayl yuborish, skill yozuvi, Word tahriri, PowerShell kodirovkasi."""

from __future__ import annotations

import zipfile

from yordamchi.teach import prepare
from yordamchi.tools.files import edit_document
from yordamchi.tools.reader import read_document
from yordamchi.tools.shell import _decode

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def test_edit_document_replaces_text_split_across_runs(tmp_path):
    p = tmp_path / "Ariza.docx"
    body = ('<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>E.A.</w:t></w:r><w:r><w:t xml:space="preserve"> Xoshimovga</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Sana: 29.11.2026</w:t></w:r></w:p>')
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>')
    r = edit_document(str(p), [{"find": "E.A. Xoshimovga", "replace": "B. Eliboyevga"},
                               {"find": "29.11.2026", "replace": "30.11.2026"}])
    assert r["replaced"] == 2
    assert read_document(str(p))["text"] == "B. Eliboyevga\nSana: 30.11.2026"
    with zipfile.ZipFile(p) as z:
        assert "<w:b/>" in z.read("word/document.xml").decode() and "[Content_Types].xml" in z.namelist()
    assert edit_document(str(p), [{"find": "yo'q matn", "replace": "x"}])["ok"] is False


def test_start_menu_typing_becomes_launch_and_shell_typing_is_dropped():
    steps = [{"type": "key", "combo": "ctrl+c", "process": "explorer.exe"},
             {"type": "text", "text": "telegram"}, {"type": "key", "combo": "enter"},      # eski yozuv: jarayonsiz
             {"type": "click", "name": "Search", "ctrl": "EditControl", "process": "telegram.exe",
              "window_title": "Telegram", "rel": [0.1, 0.1]},
             {"type": "text", "text": "kalkulyator", "process": "shell"}, {"type": "key", "combo": "esc", "process": "shell"}]
    out = prepare(steps)
    assert out[0]["type"] == "launch" and out[0]["app_name"] == "telegram" and out[0]["process"] == "telegram.exe"
    assert all(s.get("process") != "shell" for s in out)


def test_click_after_key_on_list_item_is_unsure():
    out = prepare([{"type": "launch", "process": "telegram.exe", "app": "Telegram", "window_title": "Telegram"},
                   {"type": "key", "combo": "ctrl+v", "process": "telegram.exe"},
                   {"type": "click", "name": "Bekzod Salom Received at 1:16", "ctrl": "ListItemControl",
                    "process": "telegram.exe", "window_title": "Saved Messages", "rel": [0.6, 0.7]}])
    assert out[-1]["name_unsure"] is True


def test_powershell_oem_output_is_readable():
    import ctypes

    import pytest

    if ctypes.windll.kernel32.GetOEMCP() != 866:
        pytest.skip("rus Windows (OEM 866) uchun")
    msg = "Строка 1: отсутствует завершающий символ"
    assert _decode(msg.encode("cp866")) == msg
    assert _decode("o'zbek".encode()) == "o'zbek"

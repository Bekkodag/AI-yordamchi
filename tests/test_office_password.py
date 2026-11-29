"""Ofis paketlarini aniqlash va parol so'raydigan maydonlar (Telegram passcode, arxiv paroli)."""

from __future__ import annotations

from types import SimpleNamespace

from yordamchi import office
from yordamchi.tools.windows import is_password_control


def _c(name="", ctrl="EditControl", is_pw=False):
    return SimpleNamespace(Name=name, ControlTypeName=ctrl, IsPassword=is_pw)


def test_password_fields_are_recognised():
    assert is_password_control(_c(is_pw=True))
    assert is_password_control(_c("Your passcode"))                 # Telegram qulfi (logdagi holat)
    assert is_password_control(_c("Введите пароль"))
    assert is_password_control(_c("Parolni kiriting"))
    assert not is_password_control(_c("Write a message..."))
    assert not is_password_control(_c("Your passcode", ctrl="ButtonControl"))
    assert not is_password_control(_c("Kodlash"))                     # "kod" — parol emas


def test_office_prompt_names_the_real_suite(monkeypatch):
    office.detect.cache_clear()
    monkeypatch.setattr(office, "detect", lambda: {
        "suites": {"OnlyOffice": ["ONLYOFFICE"], "LibreOffice": []},
        "defaults": {".docx": {"exe": "DesktopEditors.exe", "suite": "OnlyOffice"}}, "soffice": "x", "ms_office": False})
    line = office.prompt_line()
    assert "OnlyOffice" in line and "LibreOffice" in line and ".docx opens with OnlyOffice" in line
    monkeypatch.setattr(office, "detect", lambda: {"suites": {}, "defaults": {}, "soffice": "", "ms_office": False})
    assert "none found" in office.prompt_line()


def test_legacy_doc_uses_libreoffice_without_ms_office(tmp_path, monkeypatch):
    import zipfile

    from yordamchi.tools import reader

    conv = tmp_path / "eski.docx"
    with zipfile.ZipFile(conv, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                                        "<w:body><w:p><w:r><w:t>Eski hujjat</w:t></w:r></w:p></w:body></w:document>")
    monkeypatch.setattr(office, "detect", lambda: {"suites": {"LibreOffice": []}, "defaults": {},
                                                   "soffice": "soffice.exe", "ms_office": False})
    monkeypatch.setattr(office, "convert_with_soffice", lambda p, to="docx": conv)
    doc = tmp_path / "eski.doc"
    doc.write_bytes(b"\xd0\xcf\x11\xe0 old binary")
    assert reader._legacy(doc) == "Eski hujjat"

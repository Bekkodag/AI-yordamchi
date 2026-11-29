"""Tasdiq qoidalari: qachon foydalanuvchidan ruxsat so'raladi.

Sozlamalar → Tasdiqlar:
  confirm.mode = "har_doim"      — xavfli deb belgilangan har bir amal so'raladi (standart);
                 "muhimlarida"   — faqat muhim amallar: o'chirish, skript/PowerShell, xabar yuborish,
                                   kompyuterni o'chirish, plugin va o'z vositalaringizning o'zgartiruvchi amallari;
                 "hech_qachon"   — so'ralmaydi (pastdagi himoyadan tashqari).
Vositalar sahifasi: har bir vosita uchun "Doim tasdiq" (tools.always_confirm) yoki "Tasdiqsiz"
(tools.never_confirm). "Doim tasdiq" har qanday rejimdan ustun.
"Ha, hammasiga" javobi — shu vazifaning qolgan amallari so'ralmaydi.

O'chirib bo'lmaydigan himoya: shu vazifada veb-sahifa yoki hujjat o'qilgan bo'lsa, muhim amallar baribir
so'raladi — sahifa/hujjat ichidagi yashirin buyruq yordamchini sizning nomingizdan fayl o'chirish yoki xabar
yuborishga undashi mumkin (prompt injection).
"""

from __future__ import annotations

MODES = ("har_doim", "muhimlarida", "hech_qachon")

# Qaytarib bo'ladigan yoki kichik amallar — "muhimlarida" rejimida so'ralmaydi
MINOR = frozenset({"move_files", "copy_files", "set_volume", "close_window", "delete_skill"})
# Tashqi (begona) matnni o'qiydigan vositalar — shundan keyin muhim amal baribir so'raladi
EXTERNAL_READ = frozenset({"read_web_page", "read_document"})


def is_critical(tool) -> bool:
    return tool.name not in MINOR


def decide(tool, *, mode: str, always: set[str], never: set[str], approve_all: bool, read_external: bool) -> str:
    """Tasdiq kerak bo'lgan amal uchun: "ask" yoki "auto:<sabab>"."""
    if tool.name in always:
        return "ask"
    critical = is_critical(tool)
    if critical and read_external:
        return "ask"                                  # himoya: begona matn o'qilgan navbat
    if approve_all:
        return "auto:approve_all"
    if tool.name in never:
        return "auto:tool_setting"
    if mode == "hech_qachon":
        return "auto:mode"
    if mode == "muhimlarida" and not critical:
        return "auto:mode"
    return "ask"

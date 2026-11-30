"""OS'ga bog'liq bo'lmagan matn qoidalari (Windows va macOS oyna vositalari uchun umumiy)."""

from __future__ import annotations

import re

# Logda: Telegram parol bilan qulflangan edi, yordamchi "Your passcode" maydoniga "Saved Messages" yozgan.
# Parolni yordamchi hech qachon kiritmaydi — foydalanuvchiga aytadi, u o'zi yozadi.
PASS_NAME = re.compile(r"pass(word|code|phrase)|parol|пароль|пин-?код|\bpin\b|код доступа|secret|"
                       r"enter password|введите пароль|требуется пароль|password needed", re.IGNORECASE)
PASSWORD_NOTE = ("This is a password/passcode field. Never type into it: tell the user the app is asking for a "
                 "password (say which app) and ask them to type it themselves; continue after they say it is done.")

COUNTER = re.compile(r"\(\d+\)|‎|‏")


def clean_title(t: str) -> str:
    """'(3) 101 - ГРУППА – (247319)' -> '101 - ГРУППА' : o'qilmagan xabar sonlari va yashirin belgilarsiz."""
    t = COUNTER.sub("", t).replace("–", "-").replace("—", "-")
    return " ".join(t.split()).strip(" -")


COMBO = re.compile(r"^(?:(?:ctrl|control|alt|shift|win|cmd|command|option)\s*\+\s*)+\S{1,10}$|"
                   r"^(?:f\d{1,2}|enter|esc|tab)$", re.IGNORECASE)
SEARCH_FIELD = ("search", "поиск", "qidir", "izla", "найти", "find")
SEND_KEYS = {"enter", "return", "ctrl+enter", "cmd+enter"}

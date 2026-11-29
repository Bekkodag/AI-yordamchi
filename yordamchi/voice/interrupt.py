"""Gapni bo'lish (barge-in): yordamchi gapirayotganda yoki endi o'ylayotganda foydalanuvchi gapirib qolsa.

Odam kabi o'zini tutish:
  - ovoz eshitildi -> gapni darhol pauza qiladi va past ovozda "aha" deydi (eshityapman);
  - gap tugagach STT -> nima dedi?
      * shovqin / o'z ovozining aks-sadosi / bo'sh -> pauzadan qaytib gapini davom ettiradi;
      * "to'xta", "bas", "jim"                  -> to'xtaydi, "Xo'p." va tinglaydi;
      * "shoshma", "kut", "bir daqiqa"          -> "Xo'p, kutaman." va uzoqroq tinglaydi;
      * "uzr, gapingni bo'ldim" (boshqa so'zsiz) -> "Hechqisi yo'q, eshitaman." va tinglaydi;
      * boshqa har qanday gap                    -> qo'shimcha/tuzatish: yangi navbat.
  - o'ylayotganda (savol berilib, pauza qilingan, so'ng davom ettirilgan) -> navbat bekor qilinadi va
    savolning ikki bo'lagi birlashtirilib qayta yuboriladi.

Bu faylda faqat sof mantiq (matn tahlili) — test qilish oson; ovoz oqimi assistant.py da.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

_APOS = re.compile(r"[ʻʼ’‘`']")


def _norm(text: str) -> str:
    t = _APOS.sub("", text.lower())
    t = re.sub(r"[^\w\s]", " ", t)
    return " ".join(t.split())


# Iboralar normallashtirilgan ko'rinishda (apostrofsiz, kichik harf). Uzunroqlari oldin tekshiriladi.
STOP_PHRASES = ("toxtat", "toxta", "toxtating", "bas qil", "bas", "jim bol", "jim", "yetadi", "yetarli", "stop",
                "kerak emas", "bekor qil", "стоп", "хватит", "замолчи")
WAIT_PHRASES = ("shoshmay tur", "shoshmang", "shoshma", "sekin", "kutib tur", "kut", "bir daqiqa", "bir minut",
                "bir sekund", "bir soniya", "biroz kut", "постой", "подожди", "секунду", "минутку")
SORRY_PHRASES = ("uzr gapingizni boldim", "uzr gapingni boldim", "gapingni boldim", "gapingizni boldim",
                 "kechirasiz", "kechir", "uzr", "izvini", "извини", "извините", "прости")
# Gap boshidagi to'ldiruvchi so'zlar — "aa, shoshma" / "ha, to'xta" — ajratishga xalaqit bermasin
FILLERS = ("aa", "aaa", "eee", "ee", "hm", "hmm", "mm", "ha", "xa", "voy", "e", "ey", "ну", "а")

ECHO_SIMILARITY = 0.5   # shuncha so'zi gapirilayotgan javobda ham bo'lsa — o'z ovozining aks-sadosi


@dataclass
class Interrupt:
    kind: str                 # "noise" | "stop" | "wait" | "sorry" | "add"
    text: str = ""            # qo'shimcha qism (add uchun: iboralar olib tashlangan)


def _strip_lead(words: list[str], phrases: tuple[str, ...]) -> tuple[bool, list[str]]:
    """Gap boshida iboralardan biri bo'lsa — (True, qolgan so'zlar)."""
    for p in sorted(phrases, key=len, reverse=True):
        pw = p.split()
        if words[: len(pw)] == pw:
            return True, words[len(pw):]
    return False, words


def classify_interrupt(text: str, noise: bool = False) -> Interrupt:
    """Gapni bo'lgan matn nima ekanini aniqlaydi. `noise=True` — tashqi filtr (looks_like_noise) uni shovqin dedi."""
    full = _norm(text).split()
    i = 0

    def skip_fillers() -> None:
        nonlocal i
        while i < len(full) and full[i] in FILLERS:
            i += 1

    skip_fillers()
    if i >= len(full) or noise:
        return Interrupt("noise")
    kinds: list[str] = []
    # "uzr, shoshma, ..." — ketma-ket iboralarni yechib olamiz
    for _ in range(3):
        for kind, phrases in (("sorry", SORRY_PHRASES), ("wait", WAIT_PHRASES), ("stop", STOP_PHRASES)):
            hit, rest = _strip_lead(full[i:], phrases)
            if hit:
                kinds.append(kind)
                i = len(full) - len(rest)
                skip_fillers()
                break
        else:
            break
    if i < len(full):  # mazmun bor: "shoshma, ertaga emas bugun" — bu qo'shimcha/tuzatish
        return Interrupt("add", _drop_words(text, i) if kinds else text.strip())
    for k in ("stop", "wait", "sorry"):  # faqat iboralar: to'xta > kut > uzr
        if k in kinds:
            return Interrupt(k)
    return Interrupt("noise")


def _drop_words(text: str, n: int) -> str:
    """Asl matndan (apostrof va tinish belgilari saqlanadi) birinchi `n` normallashgan so'zni olib tashlaydi."""
    out, used = [], 0
    for tok in text.split():
        k = len(_norm(tok).split())
        if used < n:
            used += k
            continue
        out.append(tok)
    return " ".join(out).strip(" ,.-")


REPLIES = {"stop": "Xo'p.", "wait": "Xo'p, kutaman.", "sorry": "Hechqisi yo'q, eshitaman."}


def merge_question(first: str, more: str) -> str:
    """O'ylash paytida davom ettirilgan savol: ikki bo'lakni bitta savolga qo'shadi."""
    a, b = first.strip(), more.strip()
    if not a:
        return b
    if not b:
        return a
    return f"{a.rstrip('.!?')} {b}"


def interrupted_reply_note(text: str) -> str:
    """Javob o'rtasida bo'lingan qo'shimcha: model javobi oxirigacha eshitilmaganini bilsin."""
    return f"(Javobingizni oxirigacha eshitmay, gapingizni bo'ldim.) {text}".strip()


@dataclass
class BargeIn:
    during: str                                   # "speaking" | "thinking"
    fut: asyncio.Future | None = None             # gap tugagach audio (yoki None — timeout)
    result: Interrupt | None = None
    heard: str = ""                               # STT matni (log uchun)
    done: asyncio.Event = field(default_factory=asyncio.Event)

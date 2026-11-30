"""Dinamik vositalar: har so'rovda modelga faqat kerakli vosita guruhlari yuboriladi.

Nega: har bir vosita tavsifi har qadamda qayta yuboriladi (xarajatning asosiy qismi). 58 ta vosita ~22K belgi;
200 ta bo'lsa — 3-4 barobar qimmat, sekin va adashish ko'payadi. Shuning uchun:
  - YADRO (har doim): oyna/interfeys boshqaruvi, ilova ochish, eslab qolish, suhbatni tugatish, skill,
    `load_tools`;
  - qolgan guruhlar — so'rov so'zlariga qarab (o'zbek/rus/ingliz), oxirgi 2 navbatda ishlatilganlar va
    mos retseptlardagi vositalar bo'yicha;
  - yetishmasa — model `load_tools(groups=[...])` bilan o'zi qo'shadi (shu navbat davomida).
Kichik plugin va o'z vositalaringiz (jami < 1500 belgi) har doim yuboriladi.
"""

from __future__ import annotations

import re

# vosita moduli -> guruh
MODULE_GROUP = {"windows": "windows", "apps": "apps", "session": "session", "files": "files", "reader": "reading",
                "web": "web", "browser": "browser", "system": "system", "shell": "shell", "skills": "skills",
                "memory": "memory"}
CORE_GROUPS = frozenset({"windows", "apps", "session"})
CORE_TOOLS = frozenset({"remember", "run_skill"})

GROUPS = {
    "files": "find, list, open, move, copy, rename, delete files and folders; send a file to a chat "
             "(copy_files_to_clipboard); edit text in a Word .docx (edit_document)",
    "reading": "read the text of documents (Word, PDF, Excel, images via OCR), web pages, news, or the screen",
    "web": "open websites, web/YouTube search, play songs and videos",
    "browser": "browser tabs: list, switch, close, get the current link",
    "system": "volume, mute, media keys, brightness, lock, shutdown/restart, battery/CPU/RAM, clipboard",
    "shell": ("run a terminal (zsh) command and read its output (anything other tools cannot do)"
              if __import__("sys").platform == "darwin" else
              "run a PowerShell command and read its output (anything other tools cannot do)"),
    "skills": "teaching mode: start/stop teaching, list or delete taught skills",
    "memory": "forget remembered facts, show what you know and can do",
}

# So'z boshlanmalari (apostrofsiz, kichik harf). So'z shu bilan boshlansa — guruh qo'shiladi.
KEYWORDS = {
    "files": ["fayl", "papka", "jild", "hujjat", "downloads", "yuklab olingan", "yuklamalar", "ish stoli", "desktop",
              "tahrir", "ozgartir", "almashtir", "ariza", "shartnoma", "biriktir", "rasmni yubor", "faylni yubor",
              "kochir", "nusxa", "nomini", "nomla", "rasmlar", "pdf", "docx", "word", "excel", "xlsx", "savat",
              "файл", "папк", "документ", "загрузк", "file", "folder"],
    "reading": ["oqi", "oqib", "yozilgan", "mazmun", "yangilik", "maqola", "sayt", "kun uz", "daryo", "gazeta",
                "hujjat", "pdf", "word", "skaner", "rasmdagi", "ekranda", "matn", "xulosa", "qisqacha",
                "прочит", "новост", "статья", "read", "news", "summar"],
    "web": ["sayt", "och", "google", "qidir", "youtube", "yutub", "qoshiq", "musiqa", "video", "klip", "ijro",
            "qoy", "tingla", "uz", "com", "ютуб", "песн", "музык", "найди", "search", "play", "song"],
    "browser": ["vkladka", "tab", "brauzer", "chrome", "xrom", "edge", "havola", "link", "ssilka", "вкладк",
                "браузер", "ссылк"],
    "system": ["ovoz", "baland", "past", "jim", "pauza", "keyingi", "oldingi", "yorqin", "ekranni", "blok", "qulf",
               "ochir", "ochirib", "qayta yuk", "restart", "uxla", "batare", "zaryad", "protsessor", "xotira", "ram",
               "bufer", "nusxa", "громк", "звук", "яркост", "выключ", "перезагр", "батаре", "volume", "mute",
               "brightness", "shutdown", "battery", "clipboard"],
    "shell": ["powershell", "terminal", "zsh", "bash", "buyruq", "komanda", "cmd", "skript", "ip", "wifi", "internet", "tarmoq",
              "ping", "drayver", "ornat", "dastur ornat", "команд", "скрипт", "сеть", "script", "command", "network"],
    "skills": ["orgat", "orgatish", "korsataman", "skill", "malaka", "обуч", "покажу", "teach"],
    "memory": ["unut", "esingdan", "nimalarni bilasan", "nima qila olasan", "eslab qolganlar", "забуд", "forget"],
}
_APOS = re.compile(r"[ʻʼ’‘`'´]")


def _norm(text: str) -> str:
    t = _APOS.sub("", (text or "").lower())
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


def group_of(tool) -> str:
    if tool.source.startswith("plugin:"):
        return tool.source
    if tool.source.startswith("user"):
        return "user"
    mod = getattr(tool.fn, "__module__", "") or ""
    return MODULE_GROUP.get(mod.rsplit(".", 1)[-1], "other")


def keyword_groups(text: str) -> set[str]:
    words = _norm(text).split()
    padded = " " + " ".join(words) + " "
    out = set()
    for g, keys in KEYWORDS.items():
        for k in keys:
            # qisqa kalit (uz, ip, tab) faqat butun so'z: "uzr", "ipak" mos kelmasin
            if (" " in k and f" {k}" in padded) or any(w == k if len(k) <= 3 else w.startswith(k) for w in words):
                out.add(g)
                break
    return out


def select(registry, text: str, recent: set[str] | None = None, extra_text: str = "") -> set[str]:
    """Shu so'rov uchun yuboriladigan guruhlar."""
    groups = set(CORE_GROUPS) | keyword_groups(f"{text} {extra_text}") | set(recent or ())
    # kichik plugin/o'z vositalar — har doim (aks holda model ularni bilmaydi)
    import json

    small: dict[str, int] = {}
    for t in registry.all():
        g = group_of(t)
        if g == "user" or g.startswith("plugin:"):
            small[g] = small.get(g, 0) + len(json.dumps(t.schema(), ensure_ascii=False))
    total = sum(small.values())
    if total < 1500:
        groups |= set(small)
    else:
        q = set(_norm(text).split())
        for t in registry.all():
            g = group_of(t)
            if g in small and q & set(_norm(f"{t.name.replace('_', ' ')} {t.description}").split()):
                groups.add(g)
    return groups


def load_tools_schema(registry, active: set[str]) -> dict:
    """Model qo'shimcha guruh so'rashi uchun meta-vosita (faqat hali yuborilmagan guruhlar ro'yxati bilan)."""
    available = {g: d for g, d in GROUPS.items() if g not in active}
    for t in registry.all():
        g = group_of(t)
        if (g == "user" or g.startswith("plugin:")) and g not in active and g not in available:
            available[g] = f"{t.source}: {t.description.splitlines()[0][:80]}"
    lines = "; ".join(f"{g} = {d}" for g, d in available.items())
    return {"type": "function", "function": {
        "name": "load_tools",
        "description": ("Load more tools when none of the current ones fits the task. Groups: " + lines +
                        ". After this call the tools are available in your next step."),
        "parameters": {"type": "object", "properties": {"groups": {"type": "array", "items": {
            "type": "string", "enum": sorted(available) or ["none"]}}}, "required": ["groups"]}}}


def schemas(registry, active: set[str]) -> list[dict]:
    out = [t.schema() for t in registry.all()
           if t.name not in registry.disabled and (group_of(t) in active or t.name in CORE_TOOLS)]
    if set(GROUPS) - active or any(group_of(t) not in active for t in registry.all()
                                   if group_of(t) == "user" or group_of(t).startswith("plugin:")):
        out.append(load_tools_schema(registry, active))
    return out

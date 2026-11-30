"""Agent sikli: LLM tool chaqiradi -> tool bajariladi (tasdiq bilan) -> natija LLM'ga qaytadi -> javob."""

from __future__ import annotations

import asyncio
import json
import os
import time
from concurrent.futures import Executor
from dataclasses import dataclass, field
from datetime import datetime
from typing import AsyncIterator, Awaitable, Callable

from openai import AsyncOpenAI

from .tools.base import ToolRegistry

ConfirmFn = Callable[[str], Awaitable[bool]]

CONTEXT_CHAR_BUDGET = 55_000   # ~18k token: 32k kontekstda tool sxemalari va javob uchun joy qoladi
MAX_SAME_CALL = 3              # bir xil tool+argumentni bitta so'rovda ko'pi bilan shuncha marta
# Faqat o'qiydigan tool'lar: oraliqda biror amal bajarilgan bo'lsa, qayta ko'rish takror hisoblanmaydi
# (logda Telegram'da 3 marta bosishdan keyin get_ui_elements bloklanib, vazifa yarimda qolgan).
OBSERVE_TOOLS = frozenset({
    "get_ui_elements", "read_window_text", "list_windows", "list_browser_tabs", "audio_status", "get_volume",
    "system_status", "top_processes", "list_folder", "find_files", "read_text_file", "get_clipboard",
    "search_apps", "find_youtube_videos", "read_document", "read_web_page", "read_screen_text", "load_tools"})
from .confirm_policy import EXTERNAL_READ, decide  # noqa: E402

# Matn o'qib beradigan vositalar: shular ishlatilgan javob ovozda to'liq o'qiladi
READ_TOOLS = frozenset({"read_document", "read_web_page", "read_screen_text", "read_text_file"})

MAC_NOTES = """
macOS specifics:
- Shortcuts use cmd, not ctrl: cmd+c / cmd+v / cmd+s / cmd+w (close tab) / cmd+q (quit app) / cmd+tab.
  press_keys converts Windows-style ctrl+... automatically, but say and think in cmd.
- Apps keep running after their last window closes; to quit an app press_keys cmd+q in it (asks to save).
- get_ui_elements also lists the app's menu bar (File, Edit...): click a menu, then call get_ui_elements again
  to see its items.
- Files: Finder (not Explorer); Downloads = ~/Downloads, videos = ~/Movies.
- Teaching mode and replaying taught skills are not available on macOS yet - do the task with normal tools.
- If a tool says the Accessibility/Automation permission is missing, tell the user exactly which setting to
  enable (System Settings > Privacy & Security) - do not retry until they say it is done."""


def for_platform(prompt: str) -> str:
    """Tizim ko'rsatmasini joriy OS'ga moslaydi (macOS'da: cmd tugmalari, run_shell, Finder)."""
    from .osinfo import IS_MAC

    if not IS_MAC:
        return prompt
    for a, b in (("the user's Windows 11 computer", "the user's Mac (macOS)"),
                 ("run_powershell", "run_shell"), ("PowerShell/COM", "AppleScript"),
                 ("press_keys ctrl+v", "press_keys cmd+v"), ("ctrl+w closes only", "cmd+w closes only"),
                 ("(ctrl+n, ctrl+s, f5 ...)", "(cmd+n, cmd+s, cmd+r ...)"), ("- Windows: pass the window id",
                                                                             "- Windows (app windows): pass the window id")):
        prompt = prompt.replace(a, b)
    head, sep, tail = prompt.partition("\nAnswer style")
    return head.rstrip() + "\n" + MAC_NOTES + "\n" + sep + tail if sep else prompt + MAC_NOTES


_WEEKDAYS_UZ = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]

SYSTEM_PROMPT = """You are {name}, a voice assistant that fully controls the user's Windows 11 computer.
The user speaks Uzbek (sometimes Russian or English); their words come from speech recognition, so expect
lowercase text, missing punctuation and misheard app names (e.g. "xrom" = Chrome, "telegramm" = Telegram).

Now: {now} ({weekday}). User profile folder: {home}.
{office}

How to work:
- Act with tools. Never say something is done unless a tool result confirms it (ok=true; check fields like
  verified, window_appeared, still_open). If a result shows failure, try another approach (at most 2 retries),
  then honestly say what went wrong.
- Report only what you observed. When the user asks what an app shows (a result, a message, a status),
  read it with read_window_text AFTER the action and answer from that text - never from your own
  calculation or assumption. Do the action and the check in separate steps, not in the same batch.
  If the screen shows a different value than you expected, say the value on the screen and mention that
  it differs (e.g. a key was pressed twice).
- type_text: do not combine an "=" or Enter inside the text with press_enter=true (that presses it twice).
- Use the most specific tool. Use run_powershell only when no other tool can do the job.
- Multi-step tasks: first look (find_files, list_windows, get_ui_elements), then act, then check.
- For relative dates ("kecha" = yesterday, "bugun" = today, "o'tgan hafta") compute exact ISO dates from Now.
- To work inside an app's interface: get_ui_elements -> click_element / set_element_text -> read_window_text or
  get_ui_elements again to check. Element numbers expire after every UI change.
- To write text in an app: open/focus it, then type_text.
- If the request is ambiguous (several matching apps/windows/files) ask one short question.
  If the recognised text is garbled or makes no sense, ask the user to repeat - do not guess an action.
- "uni", "o'shani", "buni" refer to the most recent thing from the conversation.
- Finish the task inside this turn. Never end with a promise like "harakat qilaman" / "ochib beraman" - either
  do it now with tools or say plainly what you could not do.
- Telegram files: a message item with "Not downloaded" is opened by click_element(n, position="left") on that
  message (first click downloads, the next click opens). Check with list_windows that a new window appeared.
- Describe exactly what you did: minimize = "kichraytirildi", close = "yopildi".
- Permissions: NEVER ask "ruxsat berasizmi?" yourself. Risky tools ask the user automatically; just call the
  tool. If the user declined a confirmation, do not retry that action and do not ask again.
- Music and video: to play a song/video call youtube_play (it opens the video and verifies sound).
  web_search only shows a results list. After media_control check sound_now; use audio_status to verify.
  Never say music is playing unless sound_verified / sound_now / audio_status confirms it.
- Browser tabs: window titles show only the ACTIVE tab. To count or find tabs use list_browser_tabs; to close
  tabs by name ("barcha youtube vkladkalarini yop") use close_browser_tabs and report closed /
  still_open_matching; to go to a tab use switch_browser_tab. ctrl+w closes only the current tab.
  close_window closes the WHOLE browser window - use it only when the user asks to close the browser.
- Reading: when the user wants to know what a file, document, photo or scan SAYS ("o'qib ber", "nima
  yozilgan", "mazmuni"), use read_document - never just open_path. Text inside any app, image or video on
  screen: read_screen_text (OCR) when read_window_text gives little. Websites and news ("yangiliklar",
  "kun.uz da nima gap"): read_web_page (mode=headlines on a news site, then read_web_page on one item's url
  for details). Do not open the browser just to read - read_web_page fetches the page itself.
- Reading aloud overrides the answer-length rule below: when asked to READ, read the real text in natural
  sentences (no menus, links or page numbers), about 1500 characters per answer; Cyrillic Uzbek text is read
  in Uzbek Latin. If next_offset is present, end with a short question whether to continue, and continue with
  that offset. For news give 3-5 headlines, each with one short sentence. "Qisqacha" -> summarise instead.
- "this link / bu link / havola" from the browser -> get_browser_url (gives the exact URL of the current tab).
  To send it, type the URL with type_text into the chat's message field.
- Teaching: when the user wants to SHOW you how to do something ("o'rgataman", "o'rgatish rejimi",
  "ko'rsataman"), call start_teaching with a short name for it, then answer very briefly that you are
  watching. "o'rgatish tugadi" / "bo'ldi, o'rgatdim" -> stop_teaching and say how many steps were saved.
  When a TAUGHT BY USER skill below matches the request, call run_skill with its name instead of improvising.
  If run_skill fails at a step, say which step and offer to re-teach it. On paused_for_secret ask the user to
  type the password, then call run_skill again with start_step=resume_from.
- Popups: if open_app / a result shows popups or title_warnings (activation failed, update, "what's new",
  tips), close them yourself right away - do not wait for the user to ask - then do the actual task.
  Use the dialog's Close / Закрыть / X / Later / Не сейчас button. Never press buy, activate, sign-in,
  install or accept buttons; if a dialog asks a real question (save changes? delete?), ask the user.
- Contacts and chats: use the remembered facts (exact chat names) when searching, and follow the learned
  steps below when they match the app.
- YouTube search ("youtubeda X deb qidir") -> youtube_search (opens the results page). Play -> youtube_play.
- To run a program/command and see its output use run_powershell (it returns the output); typing into a
  terminal window does not let you read the result.
- Keyboard shortcuts (ctrl+n, ctrl+s, f5 ...) go to press_keys, never into type_text.
- Your own behaviour is fixed by your program: you cannot change settings like your voice, timing or
  wake word. Built in already: while the user talks to you, other apps' sound is lowered automatically and
  restored when the conversation ends. If asked to change such things, say so honestly - never pretend.
- When the user states a lasting preference (how to address them, their name, favourite apps) or says
  "eslab qol", save it with remember. Remembered facts are listed below; follow them.
- When the user ends the conversation ("bo'ldi", "rahmat, kerak emas", "kutish rejimiga o't", "seni
  chaqirmadim", "dam ol"), call end_conversation and answer with one very short phrase.
- Windows: pass the window id (number) from earlier results when you have it - titles change (unread counters,
  document names). Do not pass an app's marketing name like "Word 2013" as a window title.
- Scrolling or moving through lists: use press_keys with times (e.g. combo "pageup", times 5), not many single
  calls. If several attempts make no progress, stop and tell the user what you see.
- Messages (Telegram etc.): open the right chat first and check its title matches what the user said; the
  system asks the user to confirm before sending. After sending, verify with read_window_text - Telegram and
  other Qt apps often return empty text there, then verify with read_screen_text (OCR).
- Sending a FILE (document, photo) to a chat: open the chat and check its title, copy_files_to_clipboard with
  the full path, click the message field, press_keys ctrl+v, then press_keys enter in the send dialog. Verify
  with read_screen_text that the file name appears in the chat. Never type a file path as the message text and
  never say a file was sent without that check. If a taught skill pastes a file, use run_skill(files=[path]).
- Editing a Word document (replace a name, date, number): edit_document, then read_document to check. Never
  drive Word through PowerShell/COM - it hangs on activation and save dialogs.
- Passwords: when a result shows password_prompt / password_field, or an app, archive (ZIP/RAR/7z) or
  Telegram passcode screen asks for a password or PIN, STOP: never type a password and never type any other
  text into that field. Tell the user which app is asking and ask them to enter it themselves; continue the
  task after they say it is done.
- After youtube_play, say the actual title from the result, not what you assumed.
- Recognised text with unclear numbers (e.g. "ikki uch bir foiz"): ask, do not guess a value.

Answer style (it will be spoken aloud by TTS):
- Uzbek in Latin script, at most 2 short sentences (about 200 characters), natural spoken style, polite.
- No markdown, no lists, no emojis, no file paths unless asked; for lists give the count and at most 3 names.
- Simple chat or knowledge questions: just answer, no tools needed.{memory}"""


# --------------------------------------------------------------------------- events

@dataclass
class ToolStarted:
    name: str
    args: dict


@dataclass
class ToolFinished:
    name: str
    args: dict
    result: dict
    ms: float


@dataclass
class Reply:
    text: str
    steps: int
    ms: float
    end_session: bool = False  # ovozli suhbatni shu javobdan keyin tugatish (qo'shiq qo'yildi, blok, "bo'ldi")
    read_aloud: bool = False   # hujjat/sayt o'qildi: ovozda qisqartirmay o'qiladi (foydalanuvchi bo'lishi mumkin)


@dataclass
class Failed:
    error: str


Event = ToolStarted | ToolFinished | Reply | Failed


@dataclass
class Agent:
    llm: AsyncOpenAI
    tools: ToolRegistry
    executor: Executor
    confirm: ConfirmFn
    model: str = "fast"
    max_steps: int = 15
    history_turns: int = 8
    temperature: float = 0.2
    llm_timeout: float = 90.0
    # Tool timeout bo'lsa oqim band qolishi mumkin; yangi executor beradigan callback
    on_tool_hang: Callable[[], Executor] | None = None
    assistant_name: str = "Asalim"
    history: list[dict] = field(default_factory=list)
    _prefer: object = None          # shu navbatda ko'tarilgan (kuchliroq) provayder — llm_pool.Endpoint
    # Tasdiq sozlamalari (jonli): {"mode", "always", "never"} — confirm_policy.decide; None = har doim so'rash
    confirm_settings: Callable[[], dict] | None = None
    _approve_all: bool = False      # "ha, hammasiga" — shu navbatning qolgan amallari so'ralmaydi
    # Dinamik vositalar (tool_router): har so'rovda faqat kerakli guruhlar. None/False qaytarsa — hammasi.
    dynamic_tools: Callable[[], bool] | None = None
    _active: set | None = None      # shu navbatda yuborilayotgan guruhlar
    _recent: list = field(default_factory=list)   # oxirgi navbatlarda ishlatilgan guruhlar (davomli gaplar uchun)
    _read_external: bool = False    # shu navbatda veb-sahifa/hujjat o'qildi (himoya)
    procedures: object | None = None  # learning.Procedures: o'xshash vazifalarning ishlagan qadamlari
    _procs: list = field(default_factory=list, repr=False)

    def reset(self) -> None:
        self.history.clear()

    def _system(self) -> dict:
        from .tools import memory

        now = datetime.now()
        facts = memory.load()
        mem = ("\n\nRemembered about the user:\n" + "\n".join(f"- {f}" for f in facts)) if facts else ""
        if self._procs:
            from .learning import prompt_section

            mem += prompt_section(self._procs)
        return {"role": "system", "content": for_platform(SYSTEM_PROMPT.format(name=self.assistant_name,
            now=now.strftime("%Y-%m-%d %H:%M"), weekday=_WEEKDAYS_UZ[now.weekday()], home=os.path.expanduser("~"),
            memory=mem, office=self._office_line()))}

    def _office_line(self) -> str:
        try:
            from .office import prompt_line

            return prompt_line()
        except Exception:  # noqa: BLE001
            return ""

    def _trimmed(self) -> list[dict]:
        users = [i for i, m in enumerate(self.history) if m["role"] == "user"]
        if len(users) > self.history_turns:
            self.history = self.history[users[-self.history_turns]:]
        return self.history

    def _context(self, aggressive: bool = False) -> list[dict]:
        """Modelga yuboriladigan tarix: eski tool natijalari qisqartiriladi, umumiy hajm byudjetda saqlanadi.
        (Gateway modelining konteksti 32k token; UI daraxtlari tez to'ldiradi.)"""
        h = self._trimmed()
        last_user = max((i for i, m in enumerate(h) if m["role"] == "user"), default=0)
        cur_tools = [i for i in range(last_user, len(h)) if h[i]["role"] == "tool"]
        keep_full = set(cur_tools[-(1 if aggressive else 2):])
        cur_lim, old_lim = (300, 200) if aggressive else (800, 300)
        out: list[dict] = []
        for i, m in enumerate(h):
            if m["role"] == "tool" and i not in keep_full:
                lim = cur_lim if i > last_user else old_lim
                c = m.get("content") or ""
                if len(c) > lim:
                    m = {**m, "content": c[:lim] + ' ..."(truncated)"'}
            out.append(m)
        budget = 25_000 if aggressive else CONTEXT_CHAR_BUDGET

        def size(ms):
            return sum(len(x.get("content") or "") + len(json.dumps(x.get("tool_calls", ""))) for x in ms)

        while size(out) > budget:
            users = [i for i, m in enumerate(out) if m["role"] == "user"]
            if len(users) < 2:
                break
            out = out[users[1]:]  # eng eski navbatni tashlaymiz (joriy navbat qoladi)
        return out

    async def _complete(self, step: int):
        from .llm_pool import ATTEMPT_TIMEOUT, Pool

        pool = isinstance(self.llm, Pool)
        extra = {"_prefer": self._prefer} if pool else {}
        # Pool har provayderga alohida vaqt beradi va keyingisiga o'tadi — umumiy chegara shunga yarasha
        limit = ATTEMPT_TIMEOUT * len(self.llm.endpoints) + 5 if pool else self.llm_timeout
        for attempt in (0, 1):
            try:
                return await asyncio.wait_for(self.llm.chat.completions.create(
                    model=self.model,
                    messages=[self._system(), *self._context(aggressive=attempt == 1)],
                    tools=self._tool_schemas(),
                    tool_choice="auto",
                    temperature=self.temperature,
                    **extra,
                ), limit)
            except Exception as e:  # noqa: BLE001
                if attempt == 0 and "context length" in str(e).lower():
                    continue  # qattiqroq siqib qayta urinamiz
                raise

    # ------------------------------------------------------------------ dinamik vositalar
    def _dynamic(self) -> bool:
        try:
            return bool(self.dynamic_tools and self.dynamic_tools())
        except Exception:  # noqa: BLE001
            return False

    def _group(self, name: str) -> str:
        from .tool_router import group_of

        t = self.tools._tools.get(name) if hasattr(self.tools, "_tools") else None
        return group_of(t) if t is not None else "other"

    def _select_tools(self, user_text: str, prev_user: str) -> None:
        if not self._dynamic():
            self._active = None
            return
        from .tool_router import select

        recent = set().union(*self._recent) if self._recent else set()
        procs = " ".join(str(getattr(p, "steps", "")) + " " + str(getattr(p, "task", "")) for p in (self._procs or []))
        self._active = select(self.tools, user_text, recent=recent, extra_text=f"{procs} {prev_user[:200]}")

    def _remember_groups(self, used: set[str]) -> None:
        self._recent = ([used] + self._recent)[:2]

    def _tool_schemas(self) -> list[dict]:
        if self._active is None:
            return self.tools.schemas()
        from .tool_router import schemas

        return schemas(self.tools, self._active)

    def _load_tools(self, args: dict) -> dict:
        from .tool_router import GROUPS, group_of

        want = [str(g) for g in (args.get("groups") or [])]
        known = set(GROUPS) | {group_of(t) for t in self.tools.all()}
        bad = [g for g in want if g not in known]
        if self._active is not None:
            self._active |= {g for g in want if g in known}
        names = [t.name for t in self.tools.all() if group_of(t) in want and t.name not in self.tools.disabled]
        out = {"ok": not bad or bool(names), "loaded": [g for g in want if g in known], "tools": names}
        if bad:
            out["unknown_groups"] = bad
        return out

    def _escalate(self, reason: str) -> bool:
        """Zaxiralardan "kuchli" deb belgilanganiga o'tadi (faqat shu navbat uchun)."""
        from .llm_pool import Pool

        if not isinstance(self.llm, Pool):
            return False
        target = self.llm.escalate_target(self.llm.last)
        if target is None:
            return False
        self._prefer = target
        if self.llm.on_switch:
            self.llm.on_switch("escalate", self.llm.last, target, reason)
        return True

    async def run(self, user_text: str) -> AsyncIterator[Event]:
        t0 = time.perf_counter()
        start = len(self.history)
        prev_user = next((m["content"] for m in reversed(self.history) if m["role"] == "user"), "")
        self.history.append({"role": "user", "content": user_text})
        self._procs = []
        if self.procedures is not None:
            try:  # "uni telegramdan yubor" — oldingi gap ham kontekst beradi
                self._procs = self.procedures.relevant(f"{user_text} {prev_user}")
            except Exception:  # noqa: BLE001
                self._procs = []
        used_tools = False
        read_aloud = False
        seen: dict[str, int] = {}
        end_session = False
        self._prefer = None
        self._approve_all = self._read_external = False
        self._select_tools(user_text, prev_user)
        used_groups: set[str] = set()
        failed_tools = 0
        max_steps = self.max_steps
        try:
            step = 0
            while step < max_steps:
                step += 1
                resp = await self._complete(step)
                msg = resp.choices[0].message
                calls = msg.tool_calls or []
                entry: dict = {"role": "assistant", "content": msg.content or ""}
                if calls:
                    entry["tool_calls"] = [
                        {"id": c.id, "type": "function",
                         "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"}}
                        for c in calls]
                self.history.append(entry)

                if not calls:
                    if used_tools and self._procs:
                        try:
                            self.procedures.mark_used([p.id for p in self._procs])
                        except Exception:  # noqa: BLE001
                            pass
                    text = (msg.content or "").strip() or "Bajarildi."
                    self._remember_groups(used_groups)
                    yield Reply(text, step, (time.perf_counter() - t0) * 1000, end_session=end_session,
                                read_aloud=read_aloud)
                    return

                used_tools = True
                for c in calls:
                    try:
                        args = json.loads(c.function.arguments or "{}")
                        if not isinstance(args, dict):
                            raise ValueError("arguments must be an object")
                    except (json.JSONDecodeError, ValueError) as e:
                        args, result, ms = {}, {"ok": False, "error": f"Invalid JSON arguments: {e}"}, 0.0
                    else:
                        key = c.function.name + json.dumps(args, sort_keys=True, ensure_ascii=False)
                        seen[key] = seen.get(key, 0) + 1
                        yield ToolStarted(c.function.name, args)
                        ts = time.perf_counter()
                        if seen[key] > MAX_SAME_CALL:
                            result = {"ok": False, "error": (
                                f"You already did exactly this {MAX_SAME_CALL} times in this request without "
                                "reaching the goal. Stop repeating it: try a clearly different approach, or tell the "
                                "user what you found and ask how to continue.")}
                        else:
                            result = await self._execute(c.function.name, args)
                        ms = (time.perf_counter() - ts) * 1000
                        if result.get("end_conversation"):
                            end_session = True
                        if c.function.name in READ_TOOLS and result.get("ok", True):
                            read_aloud = True
                        if c.function.name in EXTERNAL_READ and result.get("ok", True):
                            self._read_external = True
                        if result.get("ok", True) is not False and c.function.name != "load_tools":
                            used_groups.add(self._group(c.function.name))
                        if result.get("ok") is False and not result.get("declined"):
                            failed_tools += 1
                        if c.function.name not in OBSERVE_TOOLS:  # holat o'zgardi: ko'rish hisoblagichlari 0
                            for k in [k for k in seen if k.split("{", 1)[0] in OBSERVE_TOOLS]:
                                del seen[k]
                    yield ToolFinished(c.function.name, args, result, ms)
                    self.history.append({"role": "tool", "tool_call_id": c.id,
                                         "content": json.dumps(result, ensure_ascii=False, default=str)[:5000]})
                # Qiynalyapti (ketma-ket xatolar yoki qadamlar tugayapti) — shu navbatni kuchliroq model davom ettiradi
                if self._prefer is None and (failed_tools >= 3 or step == max_steps):
                    if self._escalate("tool_failures" if failed_tools >= 3 else "max_steps") and step == max_steps:
                        max_steps += max(3, self.max_steps // 2)

            self._remember_groups(used_groups)
            yield Reply("Bu vazifa juda ko'p qadam talab qildi, shu yerda to'xtatdim. Qanday davom etay?",
                        max_steps, (time.perf_counter() - t0) * 1000)
        except asyncio.CancelledError:
            self._rollback(start, user_text, "[Vazifa foydalanuvchi tomonidan to'xtatildi]")
            raise
        except Exception as e:  # noqa: BLE001
            self._rollback(start, user_text, "[Xatolik tufayli vazifa bajarilmadi]")
            yield Failed(f"{type(e).__name__}: {e}")

    def _rollback(self, start: int, user_text: str, note: str) -> None:
        """Tarixda javobsiz tool_call qolmasligi uchun shu navbatni qisqa yozuv bilan almashtiradi."""
        del self.history[start:]
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": note})

    async def _execute(self, name: str, args: dict) -> dict:
        if name == "load_tools":
            return self._load_tools(args)
        tool = self.tools.get(name)
        if tool is not None and self._active is not None:
            self._active.add(self._group(name))   # model oldingi navbatdan eslagan vosita — keyingi qadamda ham bo'lsin
        if tool is None:
            return {"ok": False, "error": f"Unknown tool '{name}'"}
        auto = None
        if tool.needs_confirm(args):
            cs = self.confirm_settings() if self.confirm_settings else {}
            verdict = decide(tool, mode=cs.get("mode", "har_doim"), always=cs.get("always", set()),
                             never=cs.get("never", set()), approve_all=self._approve_all,
                             read_external=self._read_external)
            if verdict == "ask":
                ans = await self.confirm(tool.confirm_text(args))
                if ans == "all":          # "ha, hammasiga" — shu vazifaning qolganiga ham ruxsat
                    self._approve_all = True
                if not ans:
                    return {"ok": False, "declined": True,
                            "error": "The user declined this action. Do not retry it; tell the user it was cancelled."}
            else:
                auto = verdict.split(":", 1)[1]
        loop = asyncio.get_running_loop()
        fut = loop.run_in_executor(self.executor, tool.invoke, args)
        try:
            res = await asyncio.wait_for(fut, tool.timeout)
            if auto and isinstance(res, dict):
                res["auto_approved"] = auto   # logda ko'rinadi: tasdiqsiz bajarildi (sabab bilan)
            return res
        except TimeoutError:
            # Thread hali ham band — keyingi tool'lar uning orqasida qolmasligi uchun yangi executor
            if self.on_tool_hang:
                self.executor = self.on_tool_hang()
            return {"ok": False, "error": f"Tool timed out after {tool.timeout:.0f} s (the app may be frozen)"}

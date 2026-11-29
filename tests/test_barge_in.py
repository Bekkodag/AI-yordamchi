"""Gapni bo'lish: yordamchi gapirayotganda / o'ylayotganda foydalanuvchi gapirsa — odamdek munosabat."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from yordamchi.agent import Reply as AgentReply
from yordamchi.config import Settings
from yordamchi.voice.assistant import State, VoiceAssistant, VoiceConfig
from yordamchi.voice.audio import Player
from yordamchi.voice.interrupt import (BargeIn, Interrupt, classify_interrupt, interrupted_reply_note,
                                       merge_question)


# --------------------------------------------------------------------------- matn tahlili

def test_short_phrases_are_recognised():
    assert classify_interrupt("To'xta!").kind == "stop"
    assert classify_interrupt("bas").kind == "stop"
    assert classify_interrupt("Shoshma").kind == "wait"
    assert classify_interrupt("bir daqiqa").kind == "wait"
    assert classify_interrupt("Uzr, gapingni bo'ldim").kind == "sorry"
    assert classify_interrupt("kechirasiz").kind == "sorry"


def test_phrase_followed_by_content_is_an_addition():
    r = classify_interrupt("aa, shoshma, ertaga emas, bugun kerak")
    assert r == Interrupt("add", "ertaga emas, bugun kerak")
    assert classify_interrupt("uzr, yana bir narsa so'ramoqchiman") == Interrupt("add", "yana bir narsa so'ramoqchiman")
    assert classify_interrupt("yo'q, Samarqandda") == Interrupt("add", "yo'q, Samarqandda")


def test_fillers_and_silence_are_noise():
    for t in ("", "hmm", "aa", "ee"):
        assert classify_interrupt(t).kind == "noise"


def test_merge_and_note():
    assert merge_question("Toshkentda ob-havo qanday.", "ertaga") == "Toshkentda ob-havo qanday ertaga"
    assert "bo'ldim" in interrupted_reply_note("bugun emas")


# --------------------------------------------------------------------------- karnay: pauza va "aha"

def _bare_player() -> Player:
    p = Player.__new__(Player)          # qurilma ochmasdan — faqat bufer mantig'i
    import threading

    p._lock, p._buf, p._inject = threading.Lock(), bytearray(), bytearray()
    p.paused, p._last_cb = False, 0.0
    return p


def _cb(p: Player, nbytes: int) -> bytes:
    out = bytearray(nbytes)
    p._cb(out, nbytes // 2, None, None)
    return bytes(out)


def test_pause_keeps_the_rest_and_plays_backchannel_over_it():
    p = _bare_player()
    p._buf.extend(b"\x01\x00" * 100)
    p.pause()
    p.interject(b"\x07\x00" * 10)
    assert _cb(p, 40) == b"\x07\x00" * 10 + b"\x00" * 20      # "aha", keyin jimlik
    assert _cb(p, 40) == b"\x00" * 40                          # pauza: asosiy gap kutadi
    assert len(p._buf) == 200
    p.resume()
    assert _cb(p, 40) == b"\x01\x00" * 20                      # o'sha joyidan davom


# --------------------------------------------------------------------------- sessiya

def _va(**cfg) -> VoiceAssistant:
    s = Settings(gateway_url="https://x.invalid", gateway_token="t", tls_name=None, verify=True)
    va = VoiceAssistant(s, VoiceConfig(wake=False, stt_wake=False, duck=False, **cfg), status=lambda m: None)
    va._beep = lambda pcm: None
    va.ev = lambda *a, **k: None
    return va


class _Rt:
    def __init__(self, on_turn=None):
        self.turns = []
        self.on_turn = on_turn
        self.agent = SimpleNamespace(llm=None, history=[])

    async def turn(self, text, source="text"):
        self.turns.append(text)
        if self.on_turn:
            return await self.on_turn(len(self.turns), text)
        return AgentReply(f"javob {len(self.turns)}", 1, 1.0)


def _barged(kind: str, text: str = "", during: str = "speaking") -> BargeIn:
    b = BargeIn(during=during, result=Interrupt(kind, text))
    b.done.set()
    return b


async def _run(va, rt, said, heard=(), on_say=None, timeouts=None):
    va.runtime = rt
    it = iter(heard)

    async def listen(t):
        if timeouts is not None:
            timeouts.append(t)
        return next(it, None)

    async def transcribe(audio):
        return audio

    async def say(text):
        said.append(text)
        if on_say:
            return on_say(len(said), text)
        return True

    va.listen, va.transcribe, va.say = listen, transcribe, say
    va._session = asyncio.current_task()
    await va._run_session(first_text="Toshkentda ob-havo qanday")


async def test_addition_while_speaking_becomes_next_turn():
    va, rt, said = _va(), _Rt(), []
    try:
        def on_say(n, text):
            if n == 1:   # birinchi javob o'rtasida: "shoshma, ertaga uchun"
                va._barge = _barged("add", "ertaga uchun")
                return False
            return True
        await _run(va, rt, said, on_say=on_say)
        assert rt.turns == ["Toshkentda ob-havo qanday", interrupted_reply_note("ertaga uchun")]
    finally:
        va.player.close()


async def test_stop_while_speaking_says_ok_and_listens():
    va, rt, said = _va(), _Rt(), []
    try:
        def on_say(n, text):
            if n == 1:
                va._barge = _barged("stop")
                return False
            return True
        await _run(va, rt, said, on_say=on_say)
        assert said == ["javob 1", "Xo'p."] and rt.turns == ["Toshkentda ob-havo qanday"]
    finally:
        va.player.close()


async def test_wait_gives_more_time_to_think():
    va, rt, said, timeouts = _va(), _Rt(), [], []
    try:
        def on_say(n, text):
            if n == 1:
                va._barge = _barged("wait")
                return False
            return True
        await _run(va, rt, said, on_say=on_say, timeouts=timeouts)
        assert said[1] == "Xo'p, kutaman."
        assert timeouts == [30000]          # odatdagi 10 s emas — o'ylab olishi uchun 30 s
    finally:
        va.player.close()


async def test_question_continued_while_thinking_is_merged():
    va, said = _va(), []

    async def on_turn(n, text):
        if n == 1:   # savol berildi, pauza, foydalanuvchi davom etdi: "ertaga uchun"
            va._barge = _barged("add", "ertaga uchun", during="thinking")
            return None  # navbat bekor qilingan
        return AgentReply("ertaga quyoshli", 1, 1.0)

    rt = _Rt(on_turn)
    try:
        await _run(va, rt, said)
        assert rt.turns == ["Toshkentda ob-havo qanday", "Toshkentda ob-havo qanday ertaga uchun"]
        assert said == ["ertaga quyoshli"]          # chala savolga javob aytilmadi
    finally:
        va.player.close()


async def test_own_echo_resumes_the_answer():
    va = _va()
    try:
        resumed = []
        va.player.close()   # haqiqiy oqimni yopamiz, o'rniga soxta karnay
        va.player = SimpleNamespace(stop=lambda: None, resume=lambda: resumed.append(True), close=lambda: None,
                                    pause=lambda: None, interject=lambda pcm: None, playing=True, paused=False)
        va._speaking_text = "Toshkentda bugun quyoshli havo kutilmoqda"

        async def transcribe(audio):
            return "bugun quyoshli havo"          # AEC'dan o'tib ketgan o'z ovozi

        va.transcribe = transcribe
        va.state = State.LISTENING
        fut = asyncio.get_running_loop().create_future()
        fut.set_result(b"\x00" * 3200)
        b = BargeIn(during="speaking", fut=fut)
        va._barge = b
        await va._handle_barge(b)
        assert resumed == [True] and va.state == State.SPEAKING and va._barge is None
    finally:
        va.mic = None


async def test_barge_is_off_during_confirmation_and_when_disabled():
    va = _va()
    try:
        va.state = State.SPEAKING
        va.player.playing = True
        assert va._barge_armed()
        va._confirming = True
        assert not va._barge_armed()
        va._confirming = False
        va.cfg.barge_in = False
        assert not va._barge_armed()
    finally:
        va.player.close()


async def test_idle_utterance_heard_while_busy_is_queued_not_dropped():
    va = _va()
    try:
        seen = []

        async def check(audio, ref=b""):
            seen.append(audio)
            if audio == b"birinchi":
                va._idle_pending = (b"Jarvis", b"")   # tekshiruv paytida yangi gap keldi
                await asyncio.sleep(0)
        va._check_idle_utterance = check
        await va._idle_worker(b"birinchi", b"")
        assert seen == [b"birinchi", b"Jarvis"] and va._idle_pending is None
    finally:
        va.player.close()

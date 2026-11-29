"""Tasdiq sozlamalari: rejimlar, vosita bo'yicha, "ha, hammasiga" va o'chirib bo'lmaydigan himoya."""

from __future__ import annotations

from types import SimpleNamespace

from yordamchi.confirm_policy import decide
from yordamchi.tools.base import Risk, ToolRegistry
from yordamchi.voice.assistant import is_yes_all, parse_yes

T = SimpleNamespace


def d(name, **kw):
    base = dict(mode="har_doim", always=set(), never=set(), approve_all=False, read_external=False)
    return decide(T(name=name), **{**base, **kw})


def test_modes():
    assert d("delete_files") == "ask"
    assert d("delete_files", mode="muhimlarida") == "ask"
    assert d("close_window", mode="muhimlarida") == "auto:mode"
    assert d("delete_files", mode="hech_qachon") == "auto:mode"


def test_per_tool_and_always_wins():
    assert d("run_powershell", never={"run_powershell"}) == "auto:tool_setting"
    assert d("close_window", mode="hech_qachon", always={"close_window"}) == "ask"


def test_guard_after_reading_web_or_document():
    assert d("delete_files", mode="hech_qachon", read_external=True) == "ask"
    assert d("type_text", never={"type_text"}, approve_all=True, read_external=True) == "ask"
    assert d("close_window", mode="hech_qachon", read_external=True) == "auto:mode"   # kichik amal — himoya shart emas


def test_yes_all_phrases():
    assert is_yes_all("ha hammasiga") and is_yes_all("hammasiga ruxsat") and not is_yes_all("yo'q hammasi")
    assert parse_yes("ha") and not is_yes_all("ha")


def _agent(answers, settings):
    from yordamchi.agent import Agent

    reg = ToolRegistry()
    ran = []

    @reg.tool(risk=Risk.CONFIRM, confirm=lambda a: "o'chirish")
    def delete_files(paths: list[str]) -> dict:
        ran.append(paths)
        return {"deleted": paths}

    asked = []

    async def confirm(text):
        asked.append(text)
        return answers.pop(0)

    import concurrent.futures

    ag = Agent(llm=None, tools=reg, executor=concurrent.futures.ThreadPoolExecutor(1), confirm=confirm,
               confirm_settings=lambda: settings)
    return ag, asked, ran


async def test_agent_approve_all_then_no_more_questions():
    ag, asked, ran = _agent(["all"], {"mode": "har_doim"})
    r1 = await ag._execute("delete_files", {"paths": ["a"]})
    r2 = await ag._execute("delete_files", {"paths": ["b"]})
    assert len(asked) == 1 and r1["ok"] and r2["auto_approved"] == "approve_all" and ran == [["a"], ["b"]]


async def test_agent_mode_off_runs_without_asking_but_marks_it():
    ag, asked, ran = _agent([], {"mode": "hech_qachon"})
    r = await ag._execute("delete_files", {"paths": ["a"]})
    assert asked == [] and r["auto_approved"] == "mode"
    ag2, asked2, _ = _agent([False], {"mode": "hech_qachon"})
    ag2._read_external = True
    r2 = await ag2._execute("delete_files", {"paths": ["x"]})
    assert asked2 and r2["declined"]

"""Dinamik vositalar: so'rovga qarab guruhlar, oldingi navbat davomi, load_tools."""

from __future__ import annotations

import json
from types import SimpleNamespace

from yordamchi.tool_router import keyword_groups, schemas, select
from yordamchi.tools import load_all


def test_keywords_pick_groups():
    assert "reading" in keyword_groups("kun.uz dagi yangiliklarni o'qib ber")
    assert "system" in keyword_groups("ovozni pasaytir")
    assert {"files", "reading"} <= keyword_groups("yuklamalardagi pdf faylni o'qib ber")
    assert "browser" in keyword_groups("barcha vkladkalarni yop")
    assert keyword_groups("uzr, salom") == set()              # "uzr" -> "uz" emas


def test_core_is_always_sent_and_smaller_than_all():
    reg = load_all()
    act = select(reg, "salom qalaysan")
    names = {s["function"]["name"] for s in schemas(reg, act)}
    assert {"open_app", "click_element", "type_text", "remember", "run_skill", "load_tools"} <= names
    assert "delete_files" not in names and "set_volume" not in names
    assert len(json.dumps(schemas(reg, act))) < len(json.dumps(reg.schemas())) * 0.6


def test_recent_groups_keep_follow_ups_working():
    reg = load_all()
    act = select(reg, "uni o'chir", recent={"files"})
    assert "delete_files" in {s["function"]["name"] for s in schemas(reg, act)}


def _msg(text=None, calls=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=calls))],
                           usage=None)


async def test_model_can_load_more_tools_mid_task():
    from yordamchi.agent import Agent

    seen = []

    class Llm:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
            self.n = 0

        async def create(self, tools, **kw):
            seen.append({t["function"]["name"] for t in tools})
            self.n += 1
            if self.n == 1:
                call = SimpleNamespace(id="c1", function=SimpleNamespace(name="load_tools",
                                                                         arguments=json.dumps({"groups": ["shell"]})))
                return _msg(None, [call])
            return _msg("tayyor")

    ag = Agent(llm=Llm(), tools=load_all(), executor=None, confirm=None, dynamic_tools=lambda: True)
    out = [ev async for ev in ag.run("salom")]
    assert out[-1].text == "tayyor"
    assert "run_powershell" not in seen[0] and "run_powershell" in seen[1]


async def test_disabled_dynamic_sends_everything():
    from yordamchi.agent import Agent

    ag = Agent(llm=None, tools=load_all(), executor=None, confirm=None, dynamic_tools=lambda: False)
    ag._select_tools("salom", "")
    assert len(ag._tool_schemas()) == len(load_all().schemas())

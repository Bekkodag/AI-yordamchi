"""Bir nechta provayder: zaxiraga o'tish, chetlab o'tish, qiyin vazifada kuchliroq modelga ko'tarilish; katalog."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import openai

from yordamchi.llm_pool import Endpoint, Pool
from yordamchi import model_catalog as mc


def _err(cls, status):
    return cls("x", response=httpx.Response(status, request=httpx.Request("POST", "http://x")), body=None)


def _msg(text="ok", calls=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=calls))],
                           usage=SimpleNamespace(prompt_tokens=100, completion_tokens=10))


class _Client:
    def __init__(self, behaviour):
        self.behaviour = list(behaviour)
        self.models = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, model, **kw):
        self.models.append(model)
        b = self.behaviour.pop(0) if self.behaviour else "ok"
        if isinstance(b, BaseException):
            raise b
        return _msg(b)


def _pool(*clients, escalate=()):
    eps = [Endpoint(id=f"e{i}", label=f"E{i}", provider="custom", base="http://x", model=f"m{i}",
                    escalate=i in escalate, client=c) for i, c in enumerate(clients)]
    usage, switches = [], []
    pool = Pool(eps, make_client=lambda ep: None, on_usage=lambda ep, u, ms: usage.append((ep.id, u.prompt_tokens)),
                on_switch=lambda k, f, t, r: switches.append((k, f.id if f else None, t.id)))
    return pool, usage, switches


async def test_rate_limit_falls_over_and_primary_cools_down():
    a, b = _Client([_err(openai.RateLimitError, 429)]), _Client([])
    pool, usage, switches = _pool(a, b)
    r = await pool.chat.completions.create(model="ignored", messages=[])
    assert r.choices[0].message.content == "ok" and b.models == ["m1"]        # har provayder o'z modeli bilan
    assert switches == [("failover", "e0", "e1")] and usage == [("e1", 100)]
    await pool.chat.completions.create(model="x", messages=[])                # asosiy dam olmoqda — urinilmaydi
    assert a.models == ["m0"] and b.models == ["m1", "m1"]
    assert pool.status()[0]["healthy"] is False and "429" in pool.status()[0]["last_error"]


async def test_request_errors_are_not_retried_elsewhere():
    a, b = _Client([_err(openai.BadRequestError, 400)]), _Client([])
    pool, _, _ = _pool(a, b)
    try:
        await pool.chat.completions.create(model="x", messages=[])
        raise AssertionError("expected BadRequestError")
    except openai.BadRequestError:
        pass
    assert b.models == []


async def test_all_down_still_tries_the_soonest():
    a = _Client([asyncio.TimeoutError(), "ok"])
    pool, _, _ = _pool(a)
    try:
        await pool.chat.completions.create(model="x", messages=[])
    except asyncio.TimeoutError:
        pass
    assert (await pool.chat.completions.create(model="x", messages=[])).choices[0].message.content == "ok"


async def test_agent_escalates_after_repeated_tool_failures():
    from yordamchi.agent import Agent
    from yordamchi.tools.base import ToolRegistry

    calls = [SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name="nope", arguments=json.dumps({"i": i})))
             for i in range(3)]
    weak, strong = _Client([]), _Client([])

    async def weak_create(model, **kw):
        weak.models.append(model)
        return _msg("", calls) if len(weak.models) == 1 else _msg("weak final")
    weak.chat = SimpleNamespace(completions=SimpleNamespace(create=weak_create))
    pool, _, switches = _pool(weak, strong, escalate=(1,))
    agent = Agent(llm=pool, tools=ToolRegistry(), executor=None, confirm=None, max_steps=5)
    out = [ev async for ev in agent.run("qiyin vazifa")]
    assert out[-1].text == "ok" and strong.models == ["m1"]                    # 3 xatodan keyin kuchli model javob berdi
    assert ("escalate", "e0", "e1") in switches


def test_model_ids_match_catalog():
    cat = [{"id": "anthropic/claude-sonnet-5.5", "in": 3.0, "out": 15.0},
           {"id": "openai/gpt-6.2-astra", "in": 1.0, "out": 4.0},
           {"id": "openai/gpt-6.2-astra:batch", "in": 0.5, "out": 2.0}]
    assert mc.match("claude-sonnet-5-5-20261001", "anthropic", cat)["id"] == "anthropic/claude-sonnet-5.5"
    assert mc.match("gpt-6.2-astra", "openai", cat)["in"] == 1.0              # ":batch" emas
    assert mc.match("anthropic/claude-sonnet-5.5", "openrouter", cat)["out"] == 15.0
    assert mc.match("fast", "custom", cat) is None


def test_costs_and_budget():
    prof = {"prompt_per_turn": 20000, "completion_per_turn": 400, "turns_per_day": 50}
    c = mc.costs(1.0, 4.0, prof, budget=10)
    assert c["per_turn"] == round((20000 * 1 + 400 * 4) / 1e6, 5)
    assert c["budget_turns"] == int(10 / c["per_turn"]) and c["budget_days"] == round(10 / c["per_day"], 1)
    assert mc.costs(None, None, prof, 10) == {} and mc.tier(0, 0) == "bepul" and mc.tier(10, 30) == "qimmat"


def test_usage_profile_from_logs(tmp_path):
    from datetime import date

    f = tmp_path / f"{date.today():%Y-%m-%d}.jsonl"
    lines = [{"kind": "user", "text": "a"}, {"kind": "llm", "model": "fast", "prompt": 9000, "completion": 100, "ms": 800},
             {"kind": "llm", "model": "fast", "prompt": 11000, "completion": 300, "ms": 1200},
             {"kind": "user", "text": "b"}, {"kind": "llm", "model": "fast", "prompt": 10000, "completion": 200, "ms": 1000}]
    f.write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
    p = mc.usage_profile(tmp_path)
    assert not p["estimated"] and p["turns"] == 2 and p["prompt_per_turn"] == 15000 and p["completion_per_turn"] == 300
    assert p["per_model"]["fast"]["avg_ms"] == 1000

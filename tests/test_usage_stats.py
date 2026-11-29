"""Jonli sarf hisoblagichi: loglarni qisman o'qish, provayder/model bo'yicha narx, zaxiraga o'tishlar."""

from __future__ import annotations

import json
from datetime import date

from yordamchi import model_catalog as mc
from yordamchi.usage_stats import UsageStats


def _write(f, recs):
    with f.open("a", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")


def test_summary_counts_costs_and_reads_incrementally(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "openrouter_catalog", lambda force=False: [
        {"id": "deepseek/deepseek-chat", "in": 0.3, "out": 1.2, "cache_read": 0.03}])
    monkeypatch.setattr(mc, "price_overrides", lambda: {"fast": {"in": 0.0, "out": 0.0}})
    day = f"{date.today():%Y-%m-%d}"
    f = tmp_path / f"{day}.jsonl"
    _write(f, [
        {"ts": f"{day}T09:10:00", "kind": "user", "text": "salom"},
        {"ts": f"{day}T09:10:01", "kind": "llm", "endpoint": "primary", "provider": "custom", "model": "fast",
         "prompt": 10000, "completion": 200, "ms": 900},
        {"ts": f"{day}T09:12:00", "kind": "llm_switch", "how": "failover", "frm": "primary", "frm_model": "fast",
         "to": "f1", "to_model": "deepseek-chat", "reason": "HTTP 429"},
        {"ts": f"{day}T09:12:02", "kind": "llm", "endpoint": "f1", "provider": "deepseek", "model": "deepseek-chat",
         "prompt": 20000, "completion": 1000, "cached": 10000, "ms": 2100},
    ])
    st = UsageStats(tmp_path)
    s = st.summary(1, labels={"f1": "DeepSeek"})
    ds = next(m for m in s["models"] if m["model"] == "deepseek-chat")
    expect = (10000 * 0.3 + 10000 * 0.03 + 1000 * 1.2) / 1e6
    assert abs(ds["cost"] - expect) < 1e-9 and ds["label"] == "DeepSeek"
    assert s["totals"]["calls"] == 2 and s["totals"]["fallback_calls"] == 1 and s["totals"]["turns"] == 1
    assert s["switches"][0]["how"] == "failover" and s["series"][9]["calls"] == 2
    # yangi yozuv — faqat qo'shilgan qism o'qiladi, eski hisob saqlanadi
    _write(f, [{"ts": f"{day}T10:00:00", "kind": "llm", "endpoint": "primary", "provider": "custom", "model": "fast",
                "prompt": 5000, "completion": 100, "ms": 800}])
    s2 = st.summary(1)
    assert s2["totals"]["calls"] == 3 and s2["totals"]["prompt"] == 35000


def test_unknown_price_is_reported_not_guessed(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "openrouter_catalog", lambda force=False: [])
    monkeypatch.setattr(mc, "price_overrides", lambda: {})
    day = f"{date.today():%Y-%m-%d}"
    _write(tmp_path / f"{day}.jsonl", [{"ts": f"{day}T08:00:00", "kind": "llm", "endpoint": "primary",
                                        "provider": "custom", "model": "smart", "prompt": 3000, "completion": 50}])
    s = UsageStats(tmp_path).summary(1)
    assert s["models"][0]["cost"] is None and s["totals"]["unknown_price_tokens"] == 3050 and s["totals"]["cost"] == 0

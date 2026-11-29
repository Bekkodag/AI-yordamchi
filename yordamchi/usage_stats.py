"""LLM sarfi hisoblagichi: qaysi provayder va model qancha token sarfladi, narxi qancha, qachon zaxiraga o'tildi.

Manba — loglar (kind=llm har chaqiruvda, kind=llm_switch almashganda). Fayl har safar boshidan o'qilmaydi:
oxirgi o'qilgan joydan davom etadi (dashboard har 5 s so'raganda ham disk va CPU yuklanmaydi).
Narx yig'indi tokenlardan hozirgi narxlar bilan hisoblanadi — ✎ bilan narx kiritilsa, o'tgan sarf ham qayta
hisoblanadi.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path


def _blank() -> dict:
    return {"calls": 0, "prompt": 0, "completion": 0, "cached": 0, "ms": 0}


class _Day:
    def __init__(self) -> None:
        self.offset = 0
        self.size = 0
        self.models: dict[tuple, dict] = defaultdict(_blank)            # (endpoint, provider, model)
        self.hours: dict[int, dict[tuple, dict]] = defaultdict(lambda: defaultdict(_blank))
        self.switches: list[dict] = []
        self.turns = 0


class UsageStats:
    def __init__(self, log_dir: Path) -> None:
        self.dir = Path(log_dir)
        self._days: dict[str, _Day] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ o'qish
    def _scan(self, day: str) -> _Day:
        d = self._days.setdefault(day, _Day())
        f = self.dir / f"{day}.jsonl"
        try:
            size = f.stat().st_size
        except OSError:
            return d
        if size < d.offset:                      # fayl qayta yaratilgan — boshidan
            self._days[day] = d = _Day()
        if size == d.offset:
            return d
        with f.open("rb") as fh:
            fh.seek(d.offset)
            data = fh.read()
        end = data.rfind(b"\n") + 1              # chala qolgan oxirgi qator keyingi safar o'qiladi
        for raw in data[:end].splitlines():
            if b'"kind": "llm' not in raw and b'"kind": "user"' not in raw:
                continue
            try:
                r = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            kind = r.get("kind")
            if kind == "user":
                d.turns += 1
            elif kind == "llm":
                key = (r.get("endpoint") or "?", r.get("provider") or "?", r.get("model") or "?")
                hour = int(str(r.get("ts", "T00"))[11:13] or 0)
                for agg in (d.models[key], d.hours[hour][key]):
                    agg["calls"] += 1
                    agg["prompt"] += int(r.get("prompt") or 0)
                    agg["completion"] += int(r.get("completion") or 0)
                    agg["cached"] += int(r.get("cached") or 0)
                    agg["ms"] += int(r.get("ms") or 0)
            elif kind == "llm_switch":
                d.switches.append({k: r.get(k) for k in ("ts", "how", "frm", "frm_model", "to", "to_model", "reason")})
        d.offset += end
        return d

    # ------------------------------------------------------------------ hisobot
    def summary(self, days: int = 1, labels: dict[str, str] | None = None) -> dict:
        from .model_catalog import call_cost, openrouter_catalog, price_for, price_overrides

        labels = labels or {}
        today = date.today()
        keys = [str(today - timedelta(days=i)) for i in range(max(1, days))]
        with self._lock:
            ds = {k: self._scan(k) for k in keys}
        cat, over = openrouter_catalog(), price_overrides()
        prices: dict[tuple, dict] = {}

        def price(key):
            if key not in prices:
                prices[key] = price_for(key[2], key[1], cat, over)
            return prices[key]

        models: dict[tuple, dict] = defaultdict(_blank)
        for d in ds.values():
            for k, v in d.models.items():
                for f in v:
                    models[k][f] += v[f]
        rows, total_cost, unknown_tokens = [], 0.0, 0
        for k, v in models.items():
            pr = price(k)
            cost = call_cost(pr, v["prompt"], v["completion"], v["cached"])
            if cost is None:
                unknown_tokens += v["prompt"] + v["completion"]
            else:
                total_cost += cost
            rows.append({"endpoint": k[0], "label": labels.get(k[0]) or k[1], "provider": k[1], "model": k[2],
                         **v, "avg_ms": round(v["ms"] / max(1, v["calls"])), "cost": cost,
                         "price_in": pr["in"], "price_out": pr["out"], "price_source": pr["source"]})
        rows.sort(key=lambda r: (-(r["cost"] or 0), -(r["prompt"] + r["completion"])))
        # vaqt bo'yicha: bugun — soatlar, uzunroq oraliq — kunlar
        series = []
        if days <= 1:
            d = ds[keys[0]]
            for h in range(24):
                c = t = n = 0
                for k, v in d.hours.get(h, {}).items():
                    cc = call_cost(price(k), v["prompt"], v["completion"], v["cached"])
                    c += cc or 0
                    t += v["prompt"] + v["completion"]
                    n += v["calls"]
                series.append({"label": f"{h:02d}:00", "cost": round(c, 5), "tokens": t, "calls": n})
        else:
            for key in reversed(keys):
                d = ds[key]
                c = t = n = 0
                for k, v in d.models.items():
                    c += call_cost(price(k), v["prompt"], v["completion"], v["cached"]) or 0
                    t += v["prompt"] + v["completion"]
                    n += v["calls"]
                series.append({"label": key[5:], "cost": round(c, 5), "tokens": t, "calls": n})
        switches = sorted((s for d in ds.values() for s in d.switches), key=lambda s: s.get("ts") or "", reverse=True)
        tot = _blank()
        for v in models.values():
            for f in tot:
                tot[f] += v[f]
        return {"days": days, "generated": datetime.now().isoformat(timespec="seconds"),
                "totals": {**tot, "cost": round(total_cost, 5), "unknown_price_tokens": unknown_tokens,
                           "turns": sum(d.turns for d in ds.values()),
                           "fallback_calls": sum(v["calls"] for k, v in models.items() if k[0] != "primary"),
                           "switches": len(switches)},
                "models": rows, "series": series, "switches": switches[:30]}


_STATS: dict[str, UsageStats] = {}


def stats_for(log_dir: Path) -> UsageStats:
    key = str(log_dir)
    if key not in _STATS:
        _STATS[key] = UsageStats(log_dir)
    return _STATS[key]

"""Modellar katalogi va xarajat kalkulyatori.

- Provayder bergan modellar ro'yxati (`GET {base}/models`).
- Narx, kontekst, rasm/tool qo'llashi va tavsif — OpenRouter'ning ochiq katalogidan (kalit kerak emas, kuniga
  bir marta yuklanadi, data/cache/ da saqlanadi). Model nomlari provayderlarda biroz farq qiladi
  ("claude-sonnet-5-5" ↔ "anthropic/claude-sonnet-5.5") — normallashtirib moslashtiriladi.
- Narx topilmasa (o'z serveringiz: "fast", "smart") — panelda qo'lda kiritiladi (data/model_prices.json).
- O'zbekcha qisqa tavsif: inglizcha tavsif va imkoniyatlardan yordamchining o'z LLM'i bir marta yozadi
  (data/cache/model_desc_uz.json) — keyin tarmoqqa chiqilmaydi.
- Xarajat: loglardagi haqiqiy token sarfingizdan (kind=llm) — bitta buyruq va kunlik narx, byudjet necha kunga
  yetishi. Ma'lumot bo'lmasa — taxminiy profil (belgilanadi).
"""

from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .settings import DATA_DIR

CACHE_DIR = DATA_DIR / "cache"
OR_FILE = CACHE_DIR / "openrouter_models.json"
DESC_FILE = CACHE_DIR / "model_desc_uz.json"
PRICES_FILE = DATA_DIR / "model_prices.json"
OR_URL = "https://openrouter.ai/api/v1/models"
OR_TTL = 24 * 3600

# Provayder -> OpenRouter'dagi ishlab chiqaruvchi prefiksi (moslashtirishni aniqroq qiladi)
VENDOR = {"openai": "openai", "anthropic": "anthropic", "gemini": "google", "deepseek": "deepseek",
          "mistral": "mistralai", "xai": "x-ai"}
LOCAL = {"ollama", "lmstudio"}
NOT_CHAT = re.compile(r"embed|whisper|tts|transcri|dall-e|image-gen|imagen|moderation|rerank|audio|speech|realtime",
                      re.IGNORECASE)

# Taxminiy profil (log bo'lmasa): Jarvis'da har qadamda tizim ko'rsatmasi + ~70 vosita sxemasi yuboriladi
DEFAULT_PROFILE = {"prompt_per_turn": 24000, "completion_per_turn": 350, "turns_per_day": 40, "estimated": True}


# --------------------------------------------------------------------------- OpenRouter katalogi

def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def openrouter_catalog(force: bool = False) -> list[dict]:
    """Ochiq katalog (kesh 24 soat). Tarmoq bo'lmasa — eski kesh yoki bo'sh ro'yxat."""
    cached = _read_json(OR_FILE, None)
    if cached and not force and time.time() - cached.get("ts", 0) < OR_TTL:
        return cached["data"]
    try:
        import httpx

        r = httpx.get(OR_URL, timeout=20, headers={"User-Agent": "ai-yordamchi"})
        r.raise_for_status()
        data = [_slim(m) for m in r.json().get("data", []) if isinstance(m, dict) and m.get("id")]
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        OR_FILE.write_text(json.dumps({"ts": time.time(), "data": data}, ensure_ascii=False), encoding="utf-8")
        return data
    except Exception:  # noqa: BLE001
        return (cached or {}).get("data", [])


def _slim(m: dict) -> dict:
    p = m.get("pricing") or {}

    def per_m(v):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return round(x * 1_000_000, 4) if x >= 0 else None   # -1 = narx o'zgaruvchan (router modellar)

    arch = m.get("architecture") or {}
    sp = m.get("supported_parameters") or []
    return {"id": m["id"], "name": m.get("name") or m["id"], "description": (m.get("description") or "")[:600],
            "context": m.get("context_length"), "in": per_m(p.get("prompt")), "out": per_m(p.get("completion")),
            "cache_read": per_m(p.get("input_cache_read")),
            "image": "image" in (arch.get("input_modalities") or []), "tools": "tools" in sp,
            "reasoning": "reasoning" in sp or "include_reasoning" in sp}


def norm_id(model_id: str) -> str:
    """"anthropic/claude-sonnet-5.5:batch" / "claude-sonnet-5-5-20260101" -> "claude-sonnet-5-5"."""
    s = model_id.lower().split(":", 1)[0]
    s = s.rsplit("/", 1)[-1]
    s = s.replace(".", "-").replace("_", "-")
    s = re.sub(r"-(\d{8}|\d{4}-\d{2}-\d{2}|latest|preview|exp)$", "", s)
    return s


def match(model_id: str, provider: str, catalog: list[dict]) -> dict | None:
    if not catalog:
        return None
    if "/" in model_id:                                   # OpenRouter o'z id'si
        for m in catalog:
            if m["id"] == model_id:
                return m
    want = norm_id(model_id)
    vendor = VENDOR.get(provider)
    cands = [m for m in catalog if norm_id(m["id"]) == want and ":" not in m["id"]]
    if vendor:
        cands = [m for m in cands if m["id"].startswith(vendor + "/")] or cands
    return cands[0] if cands else None


# --------------------------------------------------------------------------- narx va tavsif

def price_overrides() -> dict:
    return _read_json(PRICES_FILE, {})


def set_price(model: str, price_in: float | None, price_out: float | None) -> None:
    data = price_overrides()
    if price_in is None and price_out is None:
        data.pop(model, None)
    else:
        data[model] = {"in": price_in, "out": price_out}
    PRICES_FILE.parent.mkdir(parents=True, exist_ok=True)
    PRICES_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def tier(price_in: float | None, price_out: float | None) -> str:
    if price_in is None:
        return "noma'lum"
    blended = price_in * 0.95 + (price_out or 0) * 0.05     # Jarvis'da kirish tokenlari ~95%
    if blended == 0:
        return "bepul"
    if blended < 0.5:
        return "arzon"
    if blended < 3:
        return "o'rta"
    return "qimmat"


def tags(info: dict | None, model_id: str) -> list[str]:
    if NOT_CHAT.search(model_id):
        return ["suhbat modeli emas"]
    if not info:
        return []
    out = []
    if info.get("tools") is False:
        out.append("vosita chaqira olmaydi — Jarvis uchun yaramaydi")
    if info.get("image"):
        out.append("rasm ko'radi")
    if info.get("reasoning"):
        out.append("fikrlaydi (reasoning)")
    ctx = info.get("context")
    if ctx:
        out.append(f"{ctx // 1000}K kontekst" if ctx < 1_000_000 else f"{ctx / 1_000_000:g}M kontekst")
    return out


def uz_descriptions() -> dict:
    return _read_json(DESC_FILE, {})


async def translate_descriptions(llm, model: str, items: list[dict]) -> dict:
    """Inglizcha tavsiflarni bir martalik so'rov bilan qisqa o'zbekchaga o'giradi (kesh)."""
    cache = uz_descriptions()
    todo = [i for i in items if i.get("description") and i["id"] not in cache][:30]
    if not todo:
        return cache
    prompt = ("Below are AI models with English descriptions. For each, write ONE short line in Uzbek (Latin "
              "script, max 110 characters): what it is best at and its trade-off (speed/price/quality), plain "
              "and concrete, e.g. \"Kod yozish va agent vazifalarida kuchli, lekin qimmat\". No marketing. "
              "Return only JSON: {\"<id>\": \"<uzbek line>\"}.\n\n" +
              "\n".join(f"- {i['id']}: {i['description'][:400]}" for i in todo))
    try:
        resp = await llm.chat.completions.create(model=model, temperature=0.2,
                                                 messages=[{"role": "user", "content": prompt}])
        text = resp.choices[0].message.content or ""
        m = re.search(r"\{.*\}", text, re.DOTALL)
        data = json.loads(m.group(0)) if m else {}
        for k, v in data.items():
            if isinstance(v, str) and k in {i["id"] for i in todo}:
                cache[k] = v.strip()[:160]
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        DESC_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001 — tavsif bo'lmasa ham katalog ishlaydi
        pass
    return cache


# --------------------------------------------------------------------------- foydalanish profili

def usage_profile(log_dir: Path, days: int = 14) -> dict:
    """Loglardan: bitta buyruqqa o'rtacha token, kuniga buyruqlar soni, model bo'yicha sarf."""
    tot_p = tot_c = calls = turns = 0
    active: set[str] = set()
    per_model: dict[str, dict] = defaultdict(lambda: {"prompt": 0, "completion": 0, "calls": 0, "ms": 0})
    today = date.today()
    for i in range(days):
        d = today - timedelta(days=i)
        f = log_dir / f"{d:%Y-%m-%d}.jsonl"
        if not f.exists():
            continue
        pending = False      # buyruq keldi, uning LLM chaqiruvi hali sanalmadi
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"kind": "llm"' in line:
                    try:
                        r = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    p, c = int(r.get("prompt") or 0), int(r.get("completion") or 0)
                    tot_p, tot_c, calls = tot_p + p, tot_c + c, calls + 1
                    pm = per_model[r.get("model") or "?"]
                    pm["prompt"] += p
                    pm["completion"] += c
                    pm["calls"] += 1
                    pm["ms"] += int(r.get("ms") or 0)
                    active.add(str(d))
                    if pending:      # faqat token sarfi yozilgan buyruqlar (token yozish qo'shilmasdan oldingilar emas)
                        turns, pending = turns + 1, False
                elif '"kind": "user"' in line:
                    pending = True
    if calls < 3 or turns == 0:
        return dict(DEFAULT_PROFILE, calls=calls, turns=turns, days=days, per_model={})
    return {"prompt_per_turn": round(tot_p / turns), "completion_per_turn": round(tot_c / turns),
            "turns_per_day": round(turns / max(1, len(active)), 1), "estimated": False, "calls": calls,
            "turns": turns, "active_days": len(active), "days": days, "total_prompt": tot_p,
            "total_completion": tot_c,
            "per_model": {k: dict(v, avg_ms=round(v["ms"] / max(1, v["calls"]))) for k, v in per_model.items()}}


def costs(price_in: float | None, price_out: float | None, profile: dict, budget: float) -> dict:
    """Narx 1M token uchun $. Natija: bitta buyruq, bir kun, byudjet necha buyruq/kunga yetadi."""
    if price_in is None or price_out is None:
        return {}
    per_turn = (profile["prompt_per_turn"] * price_in + profile["completion_per_turn"] * price_out) / 1_000_000
    per_day = per_turn * profile["turns_per_day"]
    out = {"per_turn": round(per_turn, 5), "per_day": round(per_day, 4), "per_month": round(per_day * 30, 2)}
    if per_turn > 0 and budget > 0:
        out["budget_turns"] = int(budget / per_turn)
        out["budget_days"] = round(budget / per_day, 1) if per_day > 0 else None
    return out


# --------------------------------------------------------------------------- endpoint katalogi

async def list_models(ep, http=None) -> list[str]:
    """Provayder API bergan modellar (Anthropic o'z sarlavhasini ham talab qilishi mumkin).
    `http` — asosiy provayder uchun TLS sozlamali (llm.tls_server_name) klient."""
    import httpx

    async with (http or httpx.AsyncClient(timeout=20)) as http:
        r = await http.get(f"{ep.base}/models", headers={"Authorization": f"Bearer {ep.key}"})
        if r.status_code in (401, 403) and "anthropic.com" in ep.base:
            r = await http.get(f"{ep.base}/models", headers={"x-api-key": ep.key, "anthropic-version": "2023-06-01"})
        r.raise_for_status()
        data = r.json()
    items = data.get("data", data) if isinstance(data, dict) else data
    return [m["id"] for m in items if isinstance(m, dict) and m.get("id")]


def price_for(model_id: str, provider: str, cat: list[dict] | None = None, over: dict | None = None) -> dict:
    """1M token narxi ($): {"in", "out", "cache_read", "source", "info"}. Narx noma'lum — in/out None."""
    cat = openrouter_catalog() if cat is None else cat
    over = price_overrides() if over is None else over
    info = match(model_id, provider, cat)
    pin, pout, src = (info or {}).get("in"), (info or {}).get("out"), "openrouter" if info else None
    cache = (info or {}).get("cache_read")
    if (pin is not None and pin < 0) or (pout is not None and pout < 0):   # eski keshda -1 qolgan bo'lsa
        pin, pout, cache, src = None, None, None, "dynamic"
    if provider in LOCAL:
        pin, pout, cache, src = 0.0, 0.0, 0.0, "local"
    if model_id in over:
        pin, pout, cache, src = over[model_id].get("in"), over[model_id].get("out"), None, "manual"
    return {"in": pin, "out": pout, "cache_read": cache, "source": src, "info": info}


def call_cost(price: dict, prompt: int, completion: int, cached: int = 0) -> float | None:
    """Bitta chaqiruv narxi ($). Keshdan o'qilgan kirish tokenlari arzonroq (narxi ma'lum bo'lsa)."""
    if price.get("in") is None or price.get("out") is None:
        return None
    cached = min(max(0, cached or 0), prompt)
    cache_price = price["cache_read"] if price.get("cache_read") is not None else price["in"]
    return ((prompt - cached) * price["in"] + cached * cache_price + completion * price["out"]) / 1_000_000


def rows(model_ids: list[str], provider: str, profile: dict, budget: float, current: str = "") -> list[dict]:
    cat = openrouter_catalog()
    over = price_overrides()
    uz = uz_descriptions()
    out = []
    for mid in model_ids:
        pr = price_for(mid, provider, cat, over)
        info, pin, pout, src = pr["info"], pr["in"], pr["out"], pr["source"]
        out.append({"id": mid, "current": mid == current, "name": (info or {}).get("name") or mid,
                    "uz": uz.get((info or {}).get("id", "")) or "", "description": (info or {}).get("description", ""),
                    "catalog_id": (info or {}).get("id"), "tags": tags(info, mid), "context": (info or {}).get("context"),
                    "in": pin, "out": pout, "price_source": src, "tier": tier(pin, pout),
                    "chat": not NOT_CHAT.search(mid), "cost": costs(pin, pout, profile, budget)})
    out.sort(key=lambda r: (not r["current"], not r["chat"], r["cost"].get("per_turn", 1e9)))
    return out

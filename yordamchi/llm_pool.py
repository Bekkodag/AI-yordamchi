"""Bir nechta LLM provayderi: zaxiraga avtomatik o'tish va qiyin vazifada kuchliroq modelga ko'tarilish.

Zanjir: asosiy provayder (Sozlamalar → LLM) + zaxiralar (panel: Modellar sahifasi, data/llm_fallbacks.json;
kalitlar tizim saqlagichida `llm.fallback.<id>.api_key`).

- Xato bo'lsa (tarmoq, vaqt tugashi, 429 limit, 5xx, kalit/model xatosi) — o'sha so'rov darhol keyingi
  provayderga yuboriladi. Buzilgan provayder bir muddat (30 s → 10 daqiqagacha) chetlab o'tiladi, keyin
  navbatdagi so'rovda yana sinab ko'riladi. Fon tekshiruvi yo'q — bo'sh turganda hech narsa ishlamaydi.
- Qiyin vazifa (agent qiynalsa) — `escalate_target()` "kuchli" deb belgilangan zaxirani beradi; agent shu
  navbatning qolgan qadamlarini o'sha model bilan davom ettiradi (asbob natijalari takrorlanmaydi).
- Har bir chaqiruvning token sarfi `on_usage` orqali logga yoziladi (xarajat kalkulyatori uchun).

Pool `AsyncOpenAI` bilan bir xil ko'rinishda: `pool.chat.completions.create(model=..., ...)`. `model`
argumenti e'tiborsiz qoldiriladi — har provayder o'z modelini ishlatadi.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from .settings import DATA_DIR, PROVIDERS, STORE

FALLBACKS_FILE = DATA_DIR / "llm_fallbacks.json"
ATTEMPT_TIMEOUT = 75.0          # bitta provayderga bitta so'rov (keyin keyingisiga o'tiladi)
COOLDOWN_MIN, COOLDOWN_MAX = 30.0, 600.0


def secret_key(fid: str) -> str:
    return f"llm.fallback.{fid}.api_key"


@dataclass
class Endpoint:
    id: str
    label: str
    provider: str
    base: str                     # to'liq OpenAI-mos manzil (…/v1)
    model: str
    key: str = field(repr=False, default="")
    escalate: bool = False        # qiyin vazifada shu modelga ko'tarilish
    client: Any = field(default=None, repr=False)
    fails: int = 0
    down_until: float = 0.0
    last_error: str = ""
    calls: int = 0
    errors: int = 0
    total_ms: float = 0.0

    def healthy(self, now: float | None = None) -> bool:
        return (now or time.monotonic()) >= self.down_until

    def public(self) -> dict:
        now = time.monotonic()
        return {"id": self.id, "label": self.label, "provider": self.provider, "base_url": self.base,
                "model": self.model, "escalate": self.escalate, "healthy": self.healthy(now),
                "down_for_s": max(0, round(self.down_until - now)), "last_error": self.last_error,
                "calls": self.calls, "errors": self.errors,
                "avg_ms": round(self.total_ms / max(1, self.calls - self.errors)) if self.calls > self.errors else None}


def _retriable(e: BaseException) -> bool:
    """Boshqa provayderda urinish mantiqlimi. Kontekst uzunligi kabi so'rovning o'z xatosi — yo'q."""
    import openai

    if isinstance(e, (asyncio.TimeoutError, TimeoutError, openai.APIConnectionError, openai.APITimeoutError,
                      openai.RateLimitError, openai.InternalServerError, openai.AuthenticationError,
                      openai.PermissionDeniedError, openai.NotFoundError)):
        return True
    if isinstance(e, openai.APIStatusError):
        if e.status_code >= 500 or e.status_code in (402, 408, 409, 429):
            return True
        msg = str(e).lower()
        if "context" in msg and "length" in msg:
            return False                       # agent o'zi tarixni siqib qayta yuboradi
        return any(w in msg for w in ("model", "tool", "function", "not supported", "unsupported", "quota",
                                      "credit", "billing", "insufficient"))
    return False


def _short(e: BaseException) -> str:
    status = getattr(e, "status_code", None)
    return (f"HTTP {status}: " if status else "") + f"{type(e).__name__}: {e}"[:200]


class _Completions:
    def __init__(self, pool: "Pool") -> None:
        self._pool = pool

    async def create(self, **kw):
        return await self._pool.create(**kw)


class _Chat:
    def __init__(self, pool: "Pool") -> None:
        self.completions = _Completions(pool)


class Pool:
    def __init__(self, endpoints: list[Endpoint], make_client: Callable[[Endpoint], Any],
                 on_usage: Callable[[Endpoint, Any, float], None] | None = None,
                 on_switch: Callable[[str, Endpoint | None, Endpoint, str], None] | None = None) -> None:
        self.endpoints = endpoints
        self._make_client = make_client
        self.on_usage = on_usage
        self.on_switch = on_switch
        self.chat = _Chat(self)
        self.last: Endpoint | None = None

    # ------------------------------------------------------------------ tanlash
    def _client(self, ep: Endpoint):
        if ep.client is None:
            ep.client = self._make_client(ep)
        return ep.client

    def order(self, prefer: Endpoint | None = None) -> list[Endpoint]:
        """Sog' provayderlar ro'yxat tartibida (prefer birinchi); hammasi "dam olayotgan" bo'lsa — eng tez
        tiklanadigani (hech bo'lmasa bittasiga urinamiz)."""
        now = time.monotonic()
        eps = ([prefer] if prefer else []) + [e for e in self.endpoints if e is not prefer]
        ok = [e for e in eps if e.healthy(now)]
        return ok or sorted(eps, key=lambda e: e.down_until)[:1]

    def escalate_target(self, current: Endpoint | None) -> Endpoint | None:
        """Qiyin vazifa uchun: "kuchli" deb belgilangan, hozirgidan boshqa, sog' provayder."""
        now = time.monotonic()
        cands = [e for e in self.endpoints if e is not current and e.healthy(now)]
        strong = [e for e in cands if e.escalate]
        return strong[0] if strong else None

    # ------------------------------------------------------------------ chaqiruv
    async def create(self, *, model: str | None = None, _prefer: Endpoint | None = None, **kw):
        last_exc: BaseException | None = None
        prev: Endpoint | None = None
        for ep in self.order(_prefer):
            t0 = time.perf_counter()
            ep.calls += 1
            try:
                resp = await asyncio.wait_for(self._client(ep).chat.completions.create(model=ep.model, **kw),
                                              ATTEMPT_TIMEOUT)
            except Exception as e:  # noqa: BLE001
                ep.errors += 1
                if not _retriable(e):
                    raise
                ep.fails += 1
                ep.down_until = time.monotonic() + min(COOLDOWN_MAX, COOLDOWN_MIN * 2 ** (ep.fails - 1))
                ep.last_error = _short(e)
                last_exc, prev = e, ep
                continue
            ms = (time.perf_counter() - t0) * 1000
            ep.total_ms += ms
            ep.fails, ep.down_until = 0, 0.0
            if prev is not None and self.on_switch:
                self.on_switch("failover", prev, ep, prev.last_error)
            self.last = ep
            if self.on_usage:
                try:
                    self.on_usage(ep, getattr(resp, "usage", None), ms)
                except Exception:  # noqa: BLE001
                    pass
            return resp
        assert last_exc is not None
        raise last_exc

    # ------------------------------------------------------------------ boshqaruv
    def status(self) -> list[dict]:
        return [dict(e.public(), primary=i == 0) for i, e in enumerate(self.endpoints)]

    def replace_fallbacks(self, fallbacks: list[Endpoint]) -> None:
        """Panel zaxiralarni o'zgartirdi — asosiy provayder va uning holati saqlanadi."""
        old = {e.id: e for e in self.endpoints[1:]}
        for f in fallbacks:
            o = old.get(f.id)
            if o and (o.base, o.model, o.key) == (f.base, f.model, f.key):
                f.client, f.fails, f.down_until, f.last_error = o.client, o.fails, o.down_until, o.last_error
                f.calls, f.errors, f.total_ms = o.calls, o.errors, o.total_ms
        self.endpoints = self.endpoints[:1] + fallbacks


# --------------------------------------------------------------------------- saqlash

def load_fallback_specs() -> list[dict]:
    try:
        data = json.loads(FALLBACKS_FILE.read_text(encoding="utf-8"))
        return [d for d in data if isinstance(d, dict) and d.get("id")]
    except (OSError, json.JSONDecodeError):
        return []


def save_fallback_specs(items: list[dict]) -> list[dict]:
    """Panel ro'yxati: tartib = navbat. Kalit faylga yozilmaydi — saqlagichga."""
    out = []
    for it in items:
        fid = str(it.get("id") or uuid.uuid4().hex[:8])
        if not str(fid).isalnum():
            raise ValueError("bad id")
        provider = it.get("provider") or "custom"
        base = (it.get("base_url") or PROVIDERS.get(provider, {}).get("base_url") or "").strip().rstrip("/")
        model = (it.get("model") or "").strip()
        if not base or not model:
            raise ValueError("base_url and model are required")
        if it.get("api_key"):
            STORE.secrets.set(secret_key(fid), str(it["api_key"]))
        out.append({"id": fid, "provider": provider, "base_url": base, "model": model,
                    "label": (it.get("label") or PROVIDERS.get(provider, {}).get("label") or provider)[:60],
                    "escalate": bool(it.get("escalate")), "enabled": it.get("enabled", True) is not False})
    keep = {o["id"] for o in out}
    for old in load_fallback_specs():
        if old["id"] not in keep:
            STORE.secrets.set(secret_key(old["id"]), None)
    FALLBACKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    FALLBACKS_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def _api_base(raw: str) -> str:
    from .config import split_base_url

    return split_base_url(raw.rstrip("/"))[1]


def fallback_endpoints() -> list[Endpoint]:
    eps = []
    for d in load_fallback_specs():
        if not d.get("enabled", True):
            continue
        eps.append(Endpoint(id=d["id"], label=d.get("label") or d["provider"], provider=d.get("provider", "custom"),
                            base=_api_base(d["base_url"]), model=d["model"],
                            key=STORE.secrets.get(secret_key(d["id"])) or "none", escalate=bool(d.get("escalate"))))
    return eps


def build_pool(settings, log=None) -> Pool:
    """Asosiy provayder (TLS sozlamalari bilan) + zaxiralar."""
    from openai import AsyncOpenAI

    from .gateway import make_http, make_llm

    primary = Endpoint(id="primary", label=PROVIDERS.get(settings.provider, {}).get("label") or "Asosiy",
                       provider=settings.provider, base=settings.llm_base, model=settings.model,
                       key=settings.gateway_token)
    primary.client = make_llm(settings, max_retries=1)

    def make_client(ep: Endpoint):
        import httpx

        return AsyncOpenAI(base_url=ep.base, api_key=ep.key or "none", max_retries=1,
                           http_client=httpx.AsyncClient(timeout=httpx.Timeout(ATTEMPT_TIMEOUT, connect=10.0)))

    def on_usage(ep: Endpoint, usage, ms: float) -> None:
        if log is None:
            return
        log.write("llm", endpoint=ep.id, provider=ep.provider, model=ep.model, ms=round(ms),
                  prompt=getattr(usage, "prompt_tokens", None), completion=getattr(usage, "completion_tokens", None),
                  cached=getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", None))

    def on_switch(kind: str, frm: Endpoint | None, to: Endpoint, reason: str) -> None:
        if log is not None:
            log.write("llm_switch", how=kind, frm=frm.id if frm else None, frm_model=frm.model if frm else None,
                      to=to.id, to_model=to.model, reason=reason[:200])

    return Pool([primary, *fallback_endpoints()], make_client, on_usage=on_usage, on_switch=on_switch)


def describe_fallbacks() -> list[dict]:
    """Panel uchun: zaxiralar ro'yxati (kalit o'rniga faqat bor/yo'q)."""
    return [dict(d, has_key=bool(STORE.secrets.get(secret_key(d["id"])))) for d in load_fallback_specs()]



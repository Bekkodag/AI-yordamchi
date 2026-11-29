"""Desktop maskot: overlay sahifasi, jonli holat oqimi, mikrofon tugmasi, Electron ishga tushirish."""

from __future__ import annotations

import pytest


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from yordamchi.api import server

    monkeypatch.setattr(server, "TOKEN_PATH", tmp_path / "api_token")
    monkeypatch.setitem(server.STATE, "runtime", None)
    monkeypatch.setitem(server.STATE, "assistant", None)
    return TestClient(server.create_app()), server


def test_overlay_requires_token_and_sets_cookie(client):
    c, server = client
    assert c.get("/overlay", follow_redirects=False).headers["location"] == "/login"
    r = c.get("/overlay?token=" + server.api_token(), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/overlay" and server.COOKIE in r.cookies
    page = c.get("/overlay")
    assert page.status_code == 200 and "/api/live" in page.text and "yordamchiDesktop" in page.text
    assert c.get("/overlay?token=wrong", follow_redirects=False).headers["location"].startswith("/login")


def test_live_stream_sends_state_and_conversation(client):
    c, server = client
    from yordamchi.runtime import TurnLog

    class VA:
        state = type("S", (), {"value": "tinglash"})()
        mic_level, out_level = 0.42, 0.0

    server.STATE["assistant"] = VA()
    c.cookies.set(server.COOKIE, server.api_token())
    with c.websocket_connect("/api/live") as ws:
        first = ws.receive_json()
        assert first == {"type": "state", "state": "tinglash", "mic": 0.42, "out": 0.0, "voice": True, "teaching": None,
                         "mascot": server.STORE.get("ui.mascot"),
                         "transparency": server.STORE.get("ui.mascot_transparency"),
                         "size": server.STORE.get("ui.mascot_size")}
        for cb in list(TurnLog.listeners):
            cb('{"ts": "x", "kind": "reply", "text": "Salom", "source": "voice"}')
            cb('{"ts": "x", "kind": "voice", "ev": "state"}')   # ichki voqealar maskotga yuborilmaydi
        got = [ws.receive_json() for _ in range(3)]
        logs = [m for m in got if m["type"] == "log"]
        assert logs == [{"type": "log", "rec": {"ts": "x", "kind": "reply", "text": "Salom", "source": "voice"}}]


def test_live_stream_rejects_without_token(client):
    c, _ = client
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), c.websocket_connect("/api/live") as ws:
        ws.receive_json()


def test_voice_listen_needs_voice_mode(client):
    c, server = client
    c.headers["Authorization"] = "Bearer " + server.api_token()
    assert c.post("/api/voice/listen").status_code == 409
    calls = []
    server.STATE["assistant"] = type("VA", (), {"trigger_threadsafe": lambda self: calls.append(1)})()
    assert c.post("/api/voice/listen").json() == {"ok": True} and calls == [1]


def test_desktop_spawn_without_electron_is_harmless(monkeypatch, tmp_path):
    from yordamchi import desktop

    monkeypatch.setattr(desktop, "DESKTOP_DIR", tmp_path / "desktop")
    assert desktop.electron_path() is None and desktop.spawn() is None
    assert "npm install" in desktop.install_hint()
    desktop.stop(None)


def test_mascot_style_setting_has_three_choices():
    from yordamchi.settings import STORE

    spec = STORE.specs["ui.mascot"]
    assert spec.default == "siri-3d"
    assert set(spec.choices) == {"siri-3d", "siri", "klassik"}


def test_mascot_transparency_is_clamped_percent():
    from yordamchi.settings import STORE, _coerce

    spec = STORE.specs["ui.mascot_transparency"]
    assert spec.type == "percent" and spec.default == 0 and spec.restart is False
    assert _coerce(spec, "45") == 45
    assert _coerce(spec, 140) == 100
    assert _coerce(spec, -5) == 0


def test_mascot_size_percent_uses_its_own_range():
    from yordamchi.settings import STORE, _coerce

    spec = STORE.specs["ui.mascot_size"]
    assert (spec.default, spec.min, spec.max, spec.restart) == (100, 50, 200, False)
    assert _coerce(spec, 10) == 50 and _coerce(spec, 150) == 150 and _coerce(spec, 999) == 200


def test_openmp_threads_do_not_spin_while_idle():
    import os

    import yordamchi  # noqa: F401

    assert os.environ.get("OMP_WAIT_POLICY") == "PASSIVE"

"""The hourly job must keep the live map fresh even when the LLM or the METAR feed misbehaves."""
import http.client
import io
import json
import time

import pytest

from kohranet import agents, service
from kohranet.ingest import live


def test_slow_agent_falls_back_to_rules(monkeypatch):
    def slow(snap):
        time.sleep(5)
        return {"sectors": {}}
    monkeypatch.setattr(agents, "generate_bulletin", slow)
    t0 = time.time()
    assert service._bulletin_with_deadline({"issued_at": "x"}, 0.3) is None
    assert time.time() - t0 < 2


def test_failing_agent_falls_back_to_rules(monkeypatch):
    def boom(snap):
        raise RuntimeError("quota")
    monkeypatch.setattr(agents, "generate_bulletin", boom)
    assert service._bulletin_with_deadline({"issued_at": "x"}, 5) is None


def test_fast_agent_is_used(monkeypatch):
    monkeypatch.setattr(agents, "generate_bulletin", lambda snap: {"ok": 1})
    assert service._bulletin_with_deadline({"issued_at": "x"}, 5) == {"ok": 1}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_awc_retries_dropped_body(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout):
        calls["n"] += 1
        if calls["n"] < 3:
            raise http.client.IncompleteRead(b"[{", 100)
        return _Resp(json.dumps([{"rawOb": "VIDP 200700Z 00000KT 0050 FG", "obsTime": 1}]).encode())
    monkeypatch.setattr(live.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(live.time, "sleep", lambda s: None)
    assert live.fetch_awc()[0]["rawOb"].startswith("VIDP")
    assert calls["n"] == 3


def test_fetch_awc_gives_up(monkeypatch):
    def always(req, timeout):
        raise http.client.IncompleteRead(b"", 10)
    monkeypatch.setattr(live.urllib.request, "urlopen", always)
    monkeypatch.setattr(live.time, "sleep", lambda s: None)
    with pytest.raises(http.client.IncompleteRead):
        live.fetch_awc()

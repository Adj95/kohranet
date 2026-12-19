"""Bad input to the public API must give 4xx JSON, never a Lambda crash."""
import json

import pytest

from kohranet import service


def ask(body, b64=False):
    ev = {"rawPath": "/ask", "requestContext": {"http": {"method": "POST"}}, "body": body}
    if b64:
        import base64
        ev.update(body=base64.b64encode(body.encode()).decode(), isBase64Encoded=True)
    return service.handle_api(ev, bucket="unused")


@pytest.mark.parametrize("body", ["not json", "[]", "123", '{"question": 123}', '{"question": null}',
                                  '{"question": "   "}', '{"question": "' + "x" * 501 + '"}'])
def test_bad_ask_bodies(body):
    r = ask(body)
    assert r["statusCode"] == 400
    assert "error" in json.loads(r["body"])


def test_base64_body_is_decoded(monkeypatch):
    monkeypatch.setattr(service, "get_json", lambda bucket, key: None)
    r = ask('{"question": "hi"}', b64=True)
    assert r["statusCode"] == 404  # parsed fine, then no snapshot


def test_unexpected_error_is_json_500(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("s3 down")
    monkeypatch.setattr(service, "get_json", boom)
    r = service.handle_api({"rawPath": "/snapshot", "requestContext": {"http": {"method": "GET"}}}, bucket="b")
    assert r["statusCode"] == 500 and json.loads(r["body"]) == {"error": "internal error"}


def test_slow_fog_desk_returns_503(monkeypatch):
    import time
    from kohranet import agents
    monkeypatch.setattr(service, "get_json", lambda bucket, key: {"issued_at": "x"})
    monkeypatch.setattr(service, "ASK_DEADLINE_S", 0.2)
    monkeypatch.setattr(agents, "fog_desk", lambda snap: (lambda q: time.sleep(2) or "late"))
    r = ask('{"question": "hi"}')
    assert r["statusCode"] == 503


def test_bad_replay_id():
    r = service.handle_api({"rawPath": "/snapshot", "queryStringParameters": {"replay": "../x", "t": "1"},
                            "requestContext": {"http": {"method": "GET"}}}, bucket="b")
    assert r["statusCode"] == 400 and json.loads(r["body"])["error"] == "invalid replay or time"

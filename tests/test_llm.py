"""Provider fallback: Bedrock first, Anthropic/OpenAI only while Bedrock is blocked."""
import pytest

from kohranet import llm


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    llm._state.update(bedrock_ok=None, checked_at=0.0, keys=None, exhausted={}, last_model=None)
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "KOHRANET_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(llm, "SECRET_NAME", "")


def test_bedrock_when_usable(monkeypatch):
    monkeypatch.setattr(llm, "_bedrock_usable", lambda: True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    assert llm.provider() == "bedrock"


def test_anthropic_when_bedrock_blocked(monkeypatch):
    monkeypatch.setattr(llm, "_bedrock_usable", lambda: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    assert llm.provider() == "anthropic"
    assert llm.describe().startswith("anthropic:")
    assert type(llm.make_model()).__name__ == "AnthropicModel"


def test_openai_when_only_openai_key(monkeypatch):
    monkeypatch.setattr(llm, "_bedrock_usable", lambda: False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    assert llm.provider() == "openai"


def test_bedrock_when_blocked_and_no_key(monkeypatch):
    monkeypatch.setattr(llm, "_bedrock_usable", lambda: False)
    assert llm.provider() == "bedrock"


def test_probe_classifies_blocked_account(monkeypatch):
    from botocore.exceptions import ClientError

    class Client:
        def converse(self, **kw):
            raise ClientError({"Error": {"Code": "ValidationException", "Message": "Operation not allowed"}}, "Converse")

    import boto3
    monkeypatch.setattr(boto3, "client", lambda *a, **k: Client())
    assert llm._bedrock_usable() is False
    llm._state["checked_at"] = 0.0

    class Throttled:
        def converse(self, **kw):
            raise ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "Converse")

    monkeypatch.setattr(boto3, "client", lambda *a, **k: Throttled())
    assert llm._bedrock_usable() is True  # transient: stay on Bedrock


def test_secret_json(monkeypatch):
    class SM:
        def get_secret_value(self, SecretId):
            return {"SecretString": '{"ANTHROPIC_API_KEY": " sk-ant-y "}'}

    import boto3
    monkeypatch.setattr(boto3, "client", lambda *a, **k: SM())
    monkeypatch.setattr(llm, "SECRET_NAME", "kohranet/llm-api-key")
    assert llm._fallback_keys() == {"ANTHROPIC_API_KEY": "sk-ant-y"}


@pytest.mark.parametrize("key,prov,cls", [("GEMINI_API_KEY", "gemini", "GeminiModel"),
                                          ("GROQ_API_KEY", "groq", "OpenAIModel")])
def test_free_tier_providers(monkeypatch, key, prov, cls):
    monkeypatch.setattr(llm, "_bedrock_usable", lambda: False)
    monkeypatch.setenv(key, "k")
    assert llm.provider() == prov
    assert type(llm.make_model()).__name__ == cls


def test_plain_text_secret_guesses_provider():
    assert llm._guess_key_name("AIzaXYZ") == "GEMINI_API_KEY"
    assert llm._guess_key_name("gsk_abc") == "GROQ_API_KEY"
    assert llm._guess_key_name("sk-ant-1") == "ANTHROPIC_API_KEY"


def test_gemini_rotates_on_daily_quota(monkeypatch):
    monkeypatch.setattr(llm, "_bedrock_usable", lambda: False)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    first = llm.make_model().config["model_id"]
    assert first == llm.GEMINI_MODELS[0]
    err = RuntimeError("429 RESOURCE_EXHAUSTED: Generate content requests per day limit exceeded on Free Tier")
    assert llm.is_quota_error(err) and llm.note_quota_error(err)
    assert llm.make_model().config["model_id"] == llm.GEMINI_MODELS[1]
    assert llm.describe() == f"gemini:{llm.GEMINI_MODELS[1]}"
    llm._state["exhausted"][first] = 0  # cool-down over: back to the first model
    assert llm.make_model().config["model_id"] == first


def test_non_quota_error_is_not_retried():
    assert not llm.is_quota_error(ValueError("bad schema"))

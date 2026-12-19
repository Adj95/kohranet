"""Model provider selection for the Strands agents.

Amazon Bedrock is the default. When Bedrock refuses calls for the whole account (for example a
new account still under AWS verification, where every Bedrock quota is 0 and calls fail with
"Operation not allowed"), the agents fall back to another provider if a key is available:
Anthropic, OpenAI, Google Gemini (free tier in Google AI Studio) or Groq (free tier). Bedrock is re-checked every few minutes, so the agents move back to it on their own
once AWS lifts the block.

Fallback keys come from the environment (ANTHROPIC_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY,
GROQ_API_KEY) or from a Secrets Manager secret (name in KOHRANET_LLM_SECRET, default
"kohranet/llm-api-key") holding a JSON object with any of those keys. Keys are never logged.
"""
from __future__ import annotations

import json
import logging
import os
import time

log = logging.getLogger(__name__)

BEDROCK_MODEL_ID = os.environ.get("KOHRANET_MODEL_ID", "global.amazon.nova-2-lite-v1:0")
BEDROCK_REGION = os.environ.get("KOHRANET_BEDROCK_REGION", os.environ.get("AWS_REGION", "ap-south-1"))
ANTHROPIC_MODEL_ID = os.environ.get("KOHRANET_ANTHROPIC_MODEL", "claude-opus-5-5")
OPENAI_MODEL_ID = os.environ.get("KOHRANET_OPENAI_MODEL", "gpt-5-mini")
# Several Gemini models, each with its own free-tier quota: when one hits its daily limit the
# agents move to the next one (and come back once the cool-down passes).
GEMINI_MODELS = [m.strip() for m in os.environ.get(
    "KOHRANET_GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3-flash-preview").split(",") if m.strip()]
GEMINI_MODEL_ID = GEMINI_MODELS[0]
GROQ_MODEL_ID = os.environ.get("KOHRANET_GROQ_MODEL", "llama-3.3-70b-versatile")
# Fallback order when Bedrock is blocked: (provider, key name).
FALLBACKS = (("anthropic", "ANTHROPIC_API_KEY"), ("openai", "OPENAI_API_KEY"),
             ("gemini", "GEMINI_API_KEY"), ("groq", "GROQ_API_KEY"))
_KEY_NAMES = tuple(k for _, k in FALLBACKS)
SECRET_NAME = os.environ.get("KOHRANET_LLM_SECRET", "kohranet/llm-api-key")
RECHECK_SECONDS = int(os.environ.get("KOHRANET_BEDROCK_RECHECK_S", "300"))

# Errors that mean "Bedrock is not usable from this account right now", not a transient failure.
_BLOCKED_CODES = {"AccessDeniedException", "ValidationException", "ResourceNotFoundException",
                  "ServiceQuotaExceededException", "UnrecognizedClientException"}

_state: dict = {"bedrock_ok": None, "checked_at": 0.0, "keys": None, "exhausted": {}, "last_model": None}


def _gemini_model() -> str:
    now = time.time()
    for m in GEMINI_MODELS:
        if _state["exhausted"].get(m, 0) <= now:
            return m
    return min(GEMINI_MODELS, key=lambda m: _state["exhausted"].get(m, 0))  # all cooling down: least bad


def is_quota_error(e: BaseException) -> bool:
    msg = f"{type(e).__name__} {e}".lower()
    return any(k in msg for k in ("resource_exhausted", "quota", "throttl", "rate limit", "429"))


def note_quota_error(e: BaseException) -> bool:
    """Mark the model that just failed as cooling down. True if another model is available to retry on."""
    m = _state.get("last_model")
    if not m or m not in GEMINI_MODELS:
        return False
    daily = "per day" in str(e).lower() or "perday" in str(e).lower()
    _state["exhausted"][m] = time.time() + (3 * 3600 if daily else 90)
    log.warning("gemini model %s %s; cooling down", m, "hit its daily quota" if daily else "is rate-limited")
    return _gemini_model() != m


def _bedrock_usable() -> bool:
    """One tiny Converse call, cached for RECHECK_SECONDS."""
    now = time.time()
    if _state["bedrock_ok"] is not None and now - _state["checked_at"] < RECHECK_SECONDS:
        return _state["bedrock_ok"]
    import boto3
    from botocore.exceptions import ClientError
    ok = True
    try:
        boto3.client("bedrock-runtime", region_name=BEDROCK_REGION).converse(
            modelId=BEDROCK_MODEL_ID, messages=[{"role": "user", "content": [{"text": "ok"}]}],
            inferenceConfig={"maxTokens": 1})
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        ok = code not in _BLOCKED_CODES
        log.warning("bedrock probe failed (%s: %s)", code, e.response.get("Error", {}).get("Message", ""))
    except Exception as e:  # noqa: BLE001 - network or config error: treat as not usable
        ok = False
        log.warning("bedrock probe failed: %s", e)
    _state.update(bedrock_ok=ok, checked_at=now)
    return ok


def _fallback_keys() -> dict:
    if _state["keys"] is not None:
        return _state["keys"]
    keys = {k: os.environ[k] for k in _KEY_NAMES if os.environ.get(k)}
    if not keys and SECRET_NAME:
        try:
            import boto3
            raw = boto3.client("secretsmanager").get_secret_value(SecretId=SECRET_NAME)["SecretString"]
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:  # plain-text secret: guess the provider from the key prefix
                data = {_guess_key_name(raw.strip()): raw.strip()}
            keys = {k: str(v).strip() for k, v in data.items() if k in _KEY_NAMES and str(v).strip()}
        except Exception as e:  # noqa: BLE001 - no secret or no permission: no fallback
            log.info("no fallback LLM key (%s)", type(e).__name__)
    _state["keys"] = keys
    return keys


def _guess_key_name(key: str) -> str:
    if key.startswith("sk-ant-"):
        return "ANTHROPIC_API_KEY"
    if key.startswith("AIza"):
        return "GEMINI_API_KEY"
    if key.startswith("gsk_"):
        return "GROQ_API_KEY"
    return "OPENAI_API_KEY"


def provider() -> str:
    """'bedrock', 'anthropic', 'openai', 'gemini' or 'groq'. Forced with KOHRANET_PROVIDER if set."""
    forced = os.environ.get("KOHRANET_PROVIDER", "").strip().lower()
    if forced:
        return forced
    if _bedrock_usable():
        return "bedrock"
    keys = _fallback_keys()
    for name, key in FALLBACKS:
        if key in keys:
            return name
    return "bedrock"  # nothing better: let the call fail and the caller fall back to rule text


def make_model():
    """A Strands model for the current provider."""
    p = provider()
    if p == "anthropic":
        from strands.models.anthropic import AnthropicModel
        return AnthropicModel(client_args={"api_key": _fallback_keys()["ANTHROPIC_API_KEY"]},
                              model_id=ANTHROPIC_MODEL_ID, max_tokens=8000)
    if p == "openai":
        from strands.models.openai import OpenAIModel
        return OpenAIModel(client_args={"api_key": _fallback_keys()["OPENAI_API_KEY"]}, model_id=OPENAI_MODEL_ID)
    if p == "gemini":
        from strands.models.gemini import GeminiModel
        _state["last_model"] = _gemini_model()
        return GeminiModel(client_args={"api_key": _fallback_keys()["GEMINI_API_KEY"], "http_options": {"timeout": 60000}},
                           model_id=_state["last_model"],
                           params={"temperature": 0.2})
    if p == "groq":  # OpenAI-compatible endpoint
        from strands.models.openai import OpenAIModel
        return OpenAIModel(client_args={"api_key": _fallback_keys()["GROQ_API_KEY"],
                                        "base_url": "https://api.groq.com/openai/v1"},
                           model_id=GROQ_MODEL_ID, params={"temperature": 0.2})
    from strands.models import BedrockModel
    return BedrockModel(model_id=BEDROCK_MODEL_ID, region_name=BEDROCK_REGION, temperature=0.2)


def describe() -> str:
    p = provider()
    return {"anthropic": f"anthropic:{ANTHROPIC_MODEL_ID}", "openai": f"openai:{OPENAI_MODEL_ID}",
            "gemini": f"gemini:{_gemini_model()}", "groq": f"groq:{GROQ_MODEL_ID}"}.get(p, f"bedrock:{BEDROCK_MODEL_ID}")

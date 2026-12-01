"""Metered text providers: Bedrock → Groq → Akamai (Converse + OpenAI-compat peers).

Text SI / curation / gray-zone / governor calls use ``complete_text`` or
``complete_on_provider``. Channel Whisper ASR stays on Groq only — there is no
Bedrock/Akamai drop-in for transcription here. See MyProblem ``docs/providers-ai.md``
and Clevertree ``docs/ai-backends.md``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

log = logging.getLogger("clevertree.providers")

DEFAULT_GROQ_TEXT_MODEL = "openai/gpt-oss-20b"
DEFAULT_AKAMAI_BASE_URL = "https://api.akamai-inference.com/v1"
DEFAULT_AKAMAI_TEXT_MODEL = "qwen3.5-9b"
# Claude 3 Haiku is EOL; use the US cross-Region inference profile for Haiku 4.5.
DEFAULT_BEDROCK_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
DEFAULT_BEDROCK_REGION = "us-east-2"

GROQ_OPENAI_BASE = "https://api.groq.com/openai/v1"


class ProviderError(RuntimeError):
    """Provider call failed without a usable completion."""

    def __init__(self, message: str, *, status: int | None = None, provider: str = ""):
        super().__init__(message)
        self.status = status
        self.provider = provider


@dataclass(frozen=True)
class TextCompletion:
    text: str
    provider: str  # groq | akamai | bedrock
    model: str
    failover: bool = False


def _truthy(name: str, default: str = "0") -> bool:
    return (os.environ.get(name) or default).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def failover_enabled() -> bool:
    """CLEVERTREE_PROVIDER_FAILOVER defaults on when unset."""
    raw = os.environ.get("CLEVERTREE_PROVIDER_FAILOVER")
    if raw is None or not str(raw).strip():
        return True
    return _truthy("CLEVERTREE_PROVIDER_FAILOVER", "1")


def failover_on_5xx() -> bool:
    return _truthy("CLEVERTREE_BEDROCK_FAILOVER_ON_5XX", "1")


def groq_api_key() -> str:
    return (os.environ.get("GROQ_API_KEY") or "").strip()


def _ignore_interpreted() -> bool:
    return _truthy("CLEVERTREE_IGNORE_INTERPRETED", "0")


def groq_text_model() -> str:
    env = (
        os.environ.get("GROQ_TEXT_MODEL")
        or os.environ.get("GROQ_SI_MODEL")
        or DEFAULT_GROQ_TEXT_MODEL
    ).strip()
    if _ignore_interpreted():
        return env
    try:
        from clevertree_chat import ai_backends

        return ai_backends.model_for("text", env_fallback=env) or env
    except Exception:
        return env


def akamai_api_key() -> str:
    return (
        os.environ.get("AKAMAI_INFERENCE_API_KEY")
        or os.environ.get("AKAMAI_API_KEY")
        or ""
    ).strip()


def akamai_base_url() -> str:
    return (
        os.environ.get("AKAMAI_INFERENCE_BASE_URL")
        or DEFAULT_AKAMAI_BASE_URL
    ).strip().rstrip("/")


def akamai_text_model() -> str:
    env = (
        os.environ.get("AKAMAI_INFERENCE_TEXT_MODEL")
        or os.environ.get("AKAMAI_TEXT_MODEL")
        or DEFAULT_AKAMAI_TEXT_MODEL
    ).strip()
    if _ignore_interpreted():
        return env
    try:
        from clevertree_chat import ai_backends

        return ai_backends.model_for("akamai", env_fallback=env) or env
    except Exception:
        return env


def akamai_configured() -> bool:
    return bool(akamai_api_key())


def bedrock_region() -> str:
    return (
        os.environ.get("CLEVERTREE_BEDROCK_REGION")
        or os.environ.get("AWS_REGION")
        or os.environ.get("AWS_DEFAULT_REGION")
        or DEFAULT_BEDROCK_REGION
    ).strip()


def bedrock_model_id() -> str:
    env = (
        os.environ.get("CLEVERTREE_BEDROCK_MODEL_ID")
        or os.environ.get("BEDROCK_MODEL_ID")
        or DEFAULT_BEDROCK_MODEL
    ).strip()
    if _ignore_interpreted():
        return env
    try:
        from clevertree_chat import ai_backends

        return ai_backends.model_for("bedrock", env_fallback=env) or env
    except Exception:
        return env


def bedrock_credentials() -> tuple[str, str, str] | None:
    """Return (access_key, secret_key, session_token) or None if incomplete."""
    access = (os.environ.get("AWS_ACCESS_KEY_ID") or "").strip()
    secret = (os.environ.get("AWS_SECRET_ACCESS_KEY") or "").strip()
    token = (os.environ.get("AWS_SESSION_TOKEN") or "").strip()
    if not access or not secret:
        return None
    return access, secret, token


def bedrock_configured() -> bool:
    return bedrock_credentials() is not None


def is_rate_limit_error(status: int | None, body: str = "") -> bool:
    if status == 429:
        return True
    lower = (body or "").lower()
    needles = (
        "rate limit",
        "rate_limit",
        "ratelimit",
        "too many requests",
        "quota",
        "tokens per day",
        "tpm",
        "rpm",
        "over capacity",
    )
    return any(n in lower for n in needles)


def parse_retry_after_s(body: str = "", *, default: float = 15.0) -> float:
    """Best-effort seconds until a peer says we may retry (from JSON error text)."""
    import re

    text = body or ""
    m = re.search(r"try again in\s+([0-9]+(?:\.[0-9]+)?)\s*s", text, re.I)
    if m:
        try:
            return max(1.0, float(m.group(1)))
        except ValueError:
            pass
    m = re.search(r"retry[_ -]?after[\"':\s]+([0-9]+(?:\.[0-9]+)?)", text, re.I)
    if m:
        try:
            return max(1.0, float(m.group(1)))
        except ValueError:
            pass
    return max(1.0, float(default))


def should_failover(status: int | None, body: str = "") -> bool:
    if is_rate_limit_error(status, body):
        return True
    if failover_on_5xx() and status is not None and 500 <= status <= 599:
        return True
    # Bedrock Anthropic first-time-use / model-access gates (propagate up to ~15m).
    lower = (body or "").lower()
    if status in {403, 404} and any(
        needle in lower
        for needle in (
            "use case",
            "model use case",
            "access denied",
            "not authorized",
            "is not authorized",
            "agreement",
        )
    ):
        return True
    return False


def _http_json(
    url: str,
    *,
    method: str = "POST",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 60.0,
) -> tuple[int, dict[str, Any] | str]:
    # Groq’s edge (Cloudflare) returns 403/1010 when User-Agent is omitted (common from VPS).
    hdrs = {"User-Agent": "clevertree-chat/1.0"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            status = getattr(resp, "status", None) or resp.getcode()
            try:
                return int(status), json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                return int(status), raw
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        try:
            parsed: dict[str, Any] | str = json.loads(raw) if raw else raw
        except json.JSONDecodeError:
            parsed = raw
        return int(exc.code), parsed


def _body_str(payload: dict[str, Any] | str) -> str:
    if isinstance(payload, str):
        return payload
    try:
        return json.dumps(payload)
    except Exception:
        return str(payload)


def complete_openai_compat(
    messages: list[dict[str, str]],
    *,
    provider: str,
    base_url: str,
    api_key: str,
    model: str,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    response_json: bool = False,
    timeout: float = 60.0,
) -> TextCompletion:
    """POST ``{base_url}/chat/completions`` (OpenAI-compatible)."""
    if not api_key:
        raise ProviderError(f"missing_{provider}_api_key", provider=provider)
    use_model = (model or "").strip()
    if not use_model:
        raise ProviderError(f"{provider}_missing_model", provider=provider)
    root = (base_url or "").strip().rstrip("/")
    if not root:
        raise ProviderError(f"{provider}_missing_base_url", provider=provider)
    payload: dict[str, Any] = {
        "model": use_model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if response_json:
        payload["response_format"] = {"type": "json_object"}
    status, data = _http_json(
        f"{root}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        body=json.dumps(payload).encode("utf-8"),
        timeout=timeout,
    )
    if status >= 400 or not isinstance(data, dict):
        raise ProviderError(
            f"{provider}_http_{status}:{_body_str(data)[:300]}",
            status=status,
            provider=provider,
        )
    choices = data.get("choices") or []
    if not choices:
        raise ProviderError(f"{provider}_empty_choices", status=status, provider=provider)
    message = choices[0].get("message") or {}
    text = str(message.get("content") or "").strip()
    # gpt-oss class: completion budget can be spent on `reasoning` with empty content.
    if not text:
        text = str(message.get("reasoning") or "").strip()
        if text and len(text) > 1200:
            text = text[:1197] + "…"
    if not text:
        raise ProviderError(f"{provider}_empty_content", status=status, provider=provider)
    return TextCompletion(text=text, provider=provider, model=use_model, failover=False)


def complete_groq(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    response_json: bool = False,
) -> TextCompletion:
    return complete_openai_compat(
        messages,
        provider="groq",
        base_url=GROQ_OPENAI_BASE,
        api_key=groq_api_key(),
        model=(model or groq_text_model()).strip(),
        temperature=temperature,
        max_tokens=max_tokens,
        response_json=response_json,
    )


def complete_akamai(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    response_json: bool = False,
) -> TextCompletion:
    return complete_openai_compat(
        messages,
        provider="akamai",
        base_url=akamai_base_url(),
        api_key=akamai_api_key(),
        model=(model or akamai_text_model()).strip(),
        temperature=temperature,
        max_tokens=max_tokens,
        response_json=response_json,
    )


def _sign_bedrock(
    *,
    method: str,
    host: str,
    path: str,
    region: str,
    body: bytes,
    access_key: str,
    secret_key: str,
    session_token: str,
) -> dict[str, str]:
    """AWS SigV4 headers for bedrock-runtime (stdlib only — no boto3 required)."""
    service = "bedrock"
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    content_type = "application/json"
    payload_hash = hashlib.sha256(body).hexdigest()
    # Match botocore: include x-amz-content-sha256 in the signed header set.
    header_map: dict[str, str] = {
        "content-type": content_type,
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if session_token:
        header_map["x-amz-security-token"] = session_token
    signed_headers = ";".join(sorted(header_map))
    canonical_headers = "".join(f"{k}:{header_map[k]}\n" for k in sorted(header_map))
    canonical_request = "\n".join(
        [
            method,
            path,
            "",
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )

    def _hmac(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    k_date = _hmac(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac(k_date, region)
    k_service = _hmac(k_region, service)
    k_signing = _hmac(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    authorization = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    headers = {
        "Content-Type": content_type,
        "Host": host,
        "X-Amz-Content-Sha256": payload_hash,
        "X-Amz-Date": amz_date,
        "Authorization": authorization,
    }
    if session_token:
        headers["X-Amz-Security-Token"] = session_token
    return headers


def complete_bedrock(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 1024,
) -> TextCompletion:
    creds = bedrock_credentials()
    if not creds:
        raise ProviderError("missing_AWS_credentials", provider="bedrock")
    access_key, secret_key, session_token = creds
    region = bedrock_region()
    use_model = (model or bedrock_model_id()).strip()
    system_parts = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
    chat_messages = []
    for m in messages:
        role = m.get("role") or "user"
        if role == "system":
            continue
        if role not in {"user", "assistant"}:
            role = "user"
        content = str(m.get("content") or "")
        chat_messages.append({"role": role, "content": [{"text": content}]})
    if not chat_messages:
        raise ProviderError("bedrock_no_messages", provider="bedrock")
    payload: dict[str, Any] = {
        "messages": chat_messages,
        "inferenceConfig": {
            "temperature": temperature,
            "maxTokens": max_tokens,
        },
    }
    if system_parts:
        payload["system"] = [{"text": "\n\n".join(system_parts)}]
    body = json.dumps(payload).encode("utf-8")
    # Prefer botocore signing+HTTP when present: urllib.request re-encodes %3A in
    # inference-profile paths to %253A and breaks stdlib SigV4.
    data = _bedrock_converse_via_botocore(
        region=region,
        model_id=use_model,
        body=body,
        access_key=access_key,
        secret_key=secret_key,
        session_token=session_token,
    )
    if data is None:
        encoded_model = quote(use_model, safe="-._~")
        # Sign the URI AWS expects (`:` → `%3A`). Send the raw model id so
        # http.client percent-encodes once; sending `%3A` gets double-encoded to
        # `%253A` and SigV4 fails with 403 (masking real 429 TPD / quota errors).
        sign_path = f"/model/{encoded_model}/converse"
        send_path = f"/model/{use_model}/converse"
        host = f"bedrock-runtime.{region}.amazonaws.com"
        headers = _sign_bedrock(
            method="POST",
            host=host,
            path=sign_path,
            region=region,
            body=body,
            access_key=access_key,
            secret_key=secret_key,
            session_token=session_token,
        )
        status, data = _http_json_raw(
            host=host,
            path=send_path,
            headers=headers,
            body=body,
            timeout=90.0,
        )
        if status >= 400 or not isinstance(data, dict):
            raise ProviderError(
                f"bedrock_http_{status}:{_body_str(data)[:300]}",
                status=status,
                provider="bedrock",
            )
    output = data.get("output") or {}
    message = output.get("message") or {}
    parts = message.get("content") or []
    texts = []
    for part in parts:
        if isinstance(part, dict) and part.get("text"):
            texts.append(str(part["text"]))
    text = "\n".join(texts).strip()
    if not text:
        raise ProviderError("bedrock_empty_content", provider="bedrock")
    return TextCompletion(text=text, provider="bedrock", model=use_model, failover=False)


def _bedrock_converse_via_botocore(
    *,
    region: str,
    model_id: str,
    body: bytes,
    access_key: str,
    secret_key: str,
    session_token: str,
) -> dict[str, Any] | None:
    """Return Converse JSON via boto3, or None if boto3/botocore is unavailable.

    Prefer the official client over hand-rolled SigV4+http.client: inference-profile
    model ids contain ``:``, and percent-encoding mismatches show up as 403 signature
    errors that hide the real Bedrock 429 TPD / quota responses.
    """
    try:
        import boto3
        from botocore.exceptions import ClientError
    except Exception:
        return None
    client = boto3.client(
        "bedrock-runtime",
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        aws_session_token=session_token or None,
    )
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception as exc:
        raise ProviderError(f"bedrock_bad_payload:{exc}", provider="bedrock") from exc
    try:
        return client.converse(modelId=model_id, **payload)
    except ClientError as exc:
        resp = getattr(exc, "response", None) or {}
        meta = resp.get("ResponseMetadata") or {}
        status = int(meta.get("HTTPStatusCode") or 0) or None
        err = resp.get("Error") or {}
        msg = err.get("Message") or str(exc)
        raise ProviderError(
            f"bedrock_http_{status or 'err'}:{msg[:300]}",
            status=status,
            provider="bedrock",
        ) from exc


def _http_json_raw(
    *,
    host: str,
    path: str,
    headers: dict[str, str],
    body: bytes,
    timeout: float = 60.0,
) -> tuple[int, dict[str, Any] | str]:
    """POST JSON over HTTPS without urllib re-encoding the path."""
    import http.client

    hdrs = {"User-Agent": "clevertree-chat/1.0"}
    hdrs.update(headers)
    # http.client sets Host itself; avoid duplicate/conflicting Host values.
    hdrs.pop("Host", None)
    hdrs.pop("host", None)
    conn = http.client.HTTPSConnection(host, timeout=timeout)
    try:
        conn.request("POST", path, body=body, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        status = int(resp.status)
        try:
            return status, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return status, raw
    finally:
        conn.close()


def complete_on_provider(
    provider: str,
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    response_json: bool = False,
) -> TextCompletion:
    """Force a single named peer (governor cross-check). No automatic failover."""
    name = (provider or "").strip().lower()
    if name == "groq":
        return complete_groq(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_json=response_json,
        )
    if name == "akamai":
        return complete_akamai(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_json=response_json,
        )
    if name == "bedrock":
        return complete_bedrock(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    raise ProviderError(f"unknown_provider:{provider}", provider=name or "unknown")


def _text_failover_order() -> list[str]:
    if _ignore_interpreted():
        return ["bedrock", "groq", "akamai"]
    try:
        from clevertree_chat import ai_backends

        order = ai_backends.failover_order()
        if order:
            return order
    except Exception:
        pass
    return ["bedrock", "groq", "akamai"]


def complete_text(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    response_json: bool = False,
    groq_model: str | None = None,
    akamai_model: str | None = None,
    bedrock_model: str | None = None,
) -> TextCompletion:
    """Failover order from interpreted snapshot (default bedrock → groq → akamai).

    Env kill-switch: CLEVERTREE_IGNORE_INTERPRETED=1.
    """
    available = {
        "groq": bool(groq_api_key()),
        "akamai": akamai_configured(),
        "bedrock": bedrock_configured(),
    }
    if not any(available.values()):
        raise ProviderError("no_text_provider_configured")

    builders = {
        "groq": lambda: complete_groq(
            messages,
            model=groq_model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_json=response_json,
        ),
        "akamai": lambda: complete_akamai(
            messages,
            model=akamai_model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_json=response_json,
        ),
        "bedrock": lambda: complete_bedrock(
            messages,
            model=bedrock_model,
            temperature=temperature,
            max_tokens=max_tokens,
        ),
    }
    chain: list[tuple[str, Any]] = []
    for name in _text_failover_order():
        if available.get(name) and name in builders:
            chain.append((name, builders[name]))
    # Any configured peer omitted from order still usable as last resort.
    for name, ok in available.items():
        if ok and name not in {n for n, _ in chain}:
            chain.append((name, builders[name]))

    if len(chain) == 1:
        name, call = chain[0]
        if name != "groq":
            log.info("text_si: using %s directly (no earlier peer key)", name)
        result = call()
        return TextCompletion(
            text=result.text,
            provider=result.provider,
            model=result.model,
            failover=False,
        )

    last_exc: ProviderError | None = None
    for idx, (name, call) in enumerate(chain):
        try:
            result = call()
            return TextCompletion(
                text=result.text,
                provider=result.provider,
                model=result.model,
                failover=idx > 0,
            )
        except ProviderError as exc:
            last_exc = exc
            body = str(exc)
            more = idx + 1 < len(chain)
            if not more:
                raise
            if not (failover_enabled() and should_failover(exc.status, body)):
                raise
            nxt = chain[idx + 1][0]
            log.warning(
                "text_si: %s %s — failing over to %s",
                name,
                exc.status or "error",
                nxt,
            )
            continue
    if last_exc:
        raise last_exc
    raise ProviderError("no_text_provider_configured")


def provider_status() -> dict[str, Any]:
    """Ops snapshot — no secrets."""
    return {
        "groq_key": bool(groq_api_key()),
        "groq_text_model": groq_text_model(),
        "akamai_key": akamai_configured(),
        "akamai_base_url": akamai_base_url(),
        "akamai_text_model": akamai_text_model(),
        "failover_enabled": failover_enabled(),
        "failover_on_5xx": failover_on_5xx(),
        "failover_order": _text_failover_order(),
        "ignore_interpreted": _ignore_interpreted(),
        "bedrock_configured": bedrock_configured(),
        "bedrock_region": bedrock_region(),
        "bedrock_model_id": bedrock_model_id(),
        "asr": {
            "provider": "groq_whisper_only",
            "bedrock_failover": False,
            "akamai_failover": False,
            "note": "Whisper ASR has no Bedrock/Akamai drop-in; use GROQ_API_KEY or CLEVERTREE_ASR_DRY_RUN",
        },
    }

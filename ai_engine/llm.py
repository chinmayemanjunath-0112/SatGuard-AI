"""Server-side LLM client using only the standard library (urllib).

The API key is read from environment variables (see .env.example) and is
never sent to the browser. Supported providers:

  LLM_PROVIDER=anthropic   -> Anthropic Messages API
  LLM_PROVIDER=openai      -> OpenAI Chat Completions (or any compatible server via LLM_BASE_URL)

If no key is set, ``is_configured()`` is False and the assistant uses demo mode.
"""
import json
import urllib.error
import urllib.request

from django.conf import settings

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o-mini"}


class LLMError(Exception):
    pass


def is_configured():
    return bool(settings.LLM_API_KEY) and settings.LLM_PROVIDER in DEFAULT_MODELS


def model_name():
    return settings.LLM_MODEL or DEFAULT_MODELS.get(settings.LLM_PROVIDER, "")


def provider_info():
    return {"configured": is_configured(), "provider": settings.LLM_PROVIDER if is_configured() else None,
            "model": model_name() if is_configured() else None}


def _post(url, headers, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=settings.LLM_TIMEOUT_S) as resp:  # noqa: S310 - fixed https endpoints
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:300]
        raise LLMError(f"Provider returned HTTP {exc.code}: {body}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMError(f"Could not reach the LLM provider: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise LLMError("Provider returned invalid JSON.") from exc


def complete(system, messages, max_tokens=700):
    """messages: [{"role": "user"|"assistant", "content": str}] -> reply text. Raises LLMError."""
    if not is_configured():
        raise LLMError("LLM is not configured.")
    if settings.LLM_PROVIDER == "anthropic":
        base = settings.LLM_BASE_URL or "https://api.anthropic.com"
        data = _post(f"{base.rstrip('/')}/v1/messages", {"x-api-key": settings.LLM_API_KEY, "anthropic-version": "2023-06-01"},
                     {"model": model_name(), "max_tokens": max_tokens, "system": system, "messages": messages})
        try:
            return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text").strip()
        except (KeyError, TypeError) as exc:
            raise LLMError("Unexpected response format from Anthropic.") from exc
    base = settings.LLM_BASE_URL or "https://api.openai.com/v1"
    data = _post(f"{base.rstrip('/')}/chat/completions", {"Authorization": f"Bearer {settings.LLM_API_KEY}"},
                 {"model": model_name(), "max_tokens": max_tokens, "messages": [{"role": "system", "content": system}] + messages})
    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError("Unexpected response format from the provider.") from exc

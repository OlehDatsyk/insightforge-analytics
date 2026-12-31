"""One function for three AI providers: send text, receive JSON that follows a schema.

The model gets no tools, no files and no connection to the database. The official SDKs are loaded only
when they are used, because together they need a lot of memory.
"""

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from app.config import get_settings
from app.errors import AiUnavailable

log = logging.getLogger("insightforge.ai")
NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Google Gemini"}
MAX_TOKENS = 8_000
_NOT_CHAT = (
    "embed", "whisper", "tts", "dall-e", "image", "audio", "realtime", "moderation", "transcribe", "sora", "veo",
    "imagen", "aqa", "live", "babbage", "davinci",
)  # fmt: skip


def complete_json(provider: str, model: str, api_key: str, system: str, user: str, schema: dict[str, Any]) -> Any:
    """Raises AiUnavailable with a message for the user if there is no usable answer."""
    calls: dict[str, Callable[..., str | None]] = {"openai": _openai, "anthropic": _anthropic, "gemini": _gemini}
    with _friendly(provider, model):
        text = calls[provider](model, api_key, system, user, schema)
    try:
        return json.loads(text or "")
    except ValueError:
        raise AiUnavailable(f"{NAMES[provider]} did not return a complete answer.") from None


def list_models(provider: str, api_key: str) -> list[str]:
    timeout = get_settings().ai_timeout_seconds
    with _friendly(provider, ""):
        if provider == "openai":
            import openai

            with openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=1) as client:
                names = [m.id for m in client.models.list()]
        elif provider == "anthropic":
            import anthropic

            with anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=1) as claude:
                names = [m.id for m in claude.models.list(limit=100)]
        else:
            from google import genai
            from google.genai import types

            with genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout * 1000)) as gemini:
                names = [
                    (m.name or "").removeprefix("models/")
                    for m in gemini.models.list()
                    if "generateContent" in (m.supported_actions or [])
                ]
    names = [n for n in names if n and not any(word in n.lower() for word in _NOT_CHAT)]
    return sorted(set(names), reverse=True)[:200]


def _openai(model: str, api_key: str, system: str, user: str, schema: dict[str, Any]) -> str | None:
    import openai

    timeout = get_settings().ai_timeout_seconds
    with openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=1) as client:
        response = client.responses.create(
            model=model,
            instructions=system,
            input=user,
            max_output_tokens=MAX_TOKENS,
            store=False,
            text={"format": {"type": "json_schema", "name": "answer", "schema": schema, "strict": True}},
        )
    return response.output_text if response.status == "completed" else None


def _anthropic(model: str, api_key: str, system: str, user: str, schema: dict[str, Any]) -> str | None:
    import anthropic

    timeout = get_settings().ai_timeout_seconds
    with anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=1) as client:
        response = client.messages.create(
            model=model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"format": {"type": "json_schema", "schema": schema}},
        )
    # A refusal, a cut-off answer or a failed schema check must never be read as an answer.
    if response.stop_reason != "end_turn":
        return None
    texts = [block.text for block in response.content if block.type == "text"]
    return texts[-1] if texts else None


def _gemini(model: str, api_key: str, system: str, user: str, schema: dict[str, Any]) -> str | None:
    from google import genai
    from google.genai import types

    timeout = get_settings().ai_timeout_seconds
    with genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout * 1000)) as client:
        response = client.models.generate_content(
            model=model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=MAX_TOKENS,
                response_mime_type="application/json",
                response_json_schema=schema,
            ),
        )
    finished = response.candidates and response.candidates[0].finish_reason == types.FinishReason.STOP
    return response.text if finished else None


@contextmanager
def _friendly(provider: str, model: str) -> Iterator[None]:
    """Turns the errors of three SDKs into messages. Neither the key nor the request is ever logged."""
    name = NAMES[provider]
    try:
        yield
    except AiUnavailable:
        raise
    except Exception as error:
        code = getattr(error, "status_code", None) or getattr(error, "code", None)
        status = code if isinstance(code, int) else None
        kind = type(error).__name__
        log.warning("AI provider %s failed: %s %s", provider, kind, status or "")
        if "Timeout" in kind:
            message = f"{name} did not answer in time."
        elif status in (401, 403) or (provider == "gemini" and status == 400 and "API key" in str(error)):
            message = f"{name} rejected the API key. An admin can check it in the workspace settings."
        elif status == 402:
            message = f"{name} reports a billing problem with this account."
        elif status == 404:
            message = f"{name} does not offer the model “{model}” for this key."
        elif status == 429:
            message = f"The rate limit or the budget of the {name} account is used up. Try again later."
        elif status == 400:
            message = f"{name} did not accept the request. The model “{model}” may not support structured answers."
        elif status and status >= 500:
            message = f"{name} has a temporary problem."
        else:
            message = f"{name} cannot be reached at the moment."
        raise AiUnavailable(message) from None

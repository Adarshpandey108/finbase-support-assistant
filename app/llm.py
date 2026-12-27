"""Ask an LLM for a JSON reply. If one model is slow, down or out of free quota, the next one is used."""

import json
import logging
from dataclasses import dataclass, field

import httpx

from app import config

log = logging.getLogger("finbase")
client = httpx.Client()


class LLMUnavailable(Exception):
    pass


@dataclass
class Provider:
    name: str
    url: str
    key: str
    model: str
    options: dict = field(default_factory=dict)
    seconds: float = 6  # without a reply after this time, the next model is tried


@dataclass
class LLMReply:
    data: dict
    model: str
    tokens_in: int
    tokens_out: int


# Both services accept the same OpenAI-style request. The task is to copy facts out of a few
# sections, not to solve a problem, so the models run with as little "thinking" as they allow.
GEMINI = {
    "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "key": config.GEMINI_API_KEY,
    "options": {"reasoning_effort": "minimal"},
}
GROQ = {
    "url": "https://api.groq.com/openai/v1/chat/completions",
    "key": config.GROQ_API_KEY,
    "options": {"reasoning_effort": "low", "include_reasoning": False},
}
# Each model has a free daily limit of its own. The older Gemini model usually answers within two
# seconds, but about one call in ten hangs, so it gets less time than the others.
PROVIDERS = {
    "gemini": Provider("gemini", model=config.GEMINI_MODEL, **GEMINI),
    "gemini-backup": Provider("gemini-backup", model=config.GEMINI_BACKUP_MODEL, seconds=4, **GEMINI),
    "groq": Provider("groq", model=config.GROQ_MODEL, **GROQ),
    "groq-backup": Provider("groq-backup", model=config.GROQ_BACKUP_MODEL, **GROQ),
}


def ask(system: str, user: str, schema: dict, order: list[str]) -> LLMReply:
    for name in order:
        provider = PROVIDERS[name]
        if not provider.key:
            continue
        try:
            return _call(provider, system, user, schema)
        except (httpx.HTTPError, KeyError, ValueError) as error:
            log.warning("%s failed: %s", name, _reason(error))
    raise LLMUnavailable


def _reason(error: Exception) -> str:
    """Why a call failed, such as a daily limit that is used up. Never the request itself."""
    try:
        body = error.response.json()
        message = (body[0] if isinstance(body, list) else body)["error"]["message"]
        return f"{error.response.status_code} {' '.join(message.split())[:600]}"
    except (AttributeError, LookupError, TypeError, ValueError):
        return type(error).__name__


def _call(provider: Provider, system: str, user: str, schema: dict) -> LLMReply:
    response = client.post(
        provider.url,
        headers={"Authorization": f"Bearer {provider.key}"},
        json={
            "model": provider.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "reply", "strict": True, "schema": schema},
            },
            **provider.options,
        },
        timeout=provider.seconds,
    )
    response.raise_for_status()
    body = response.json()
    usage = body.get("usage", {})
    return LLMReply(
        data=json.loads(body["choices"][0]["message"]["content"]),
        model=provider.model,
        tokens_in=usage.get("prompt_tokens", 0),
        tokens_out=usage.get("completion_tokens", 0),
    )

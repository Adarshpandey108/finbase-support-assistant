import json

import httpx
import pytest

from app import llm
from app.answer import ORDER


@pytest.fixture
def providers(monkeypatch):
    """Answer the calls to all models here, and remember which ones were called."""
    called = []

    def prepare(failing: dict[str, int]):
        def handle(request: httpx.Request) -> httpx.Response:
            model = json.loads(request.content)["model"]
            name = next(name for name in ORDER if llm.PROVIDERS[name].model == model)
            called.append(name)
            if name in failing:
                return httpx.Response(failing[name], json={"error": {"message": "daily limit\nis used up"}})
            message = {"content": json.dumps({"from": name})}
            return httpx.Response(200, json={"choices": [{"message": message}]})

        monkeypatch.setattr(llm, "client", httpx.Client(transport=httpx.MockTransport(handle)))
        for name in ORDER:
            monkeypatch.setattr(llm.PROVIDERS[name], "key", "test-key")
        return called

    return prepare


def ask():
    return llm.ask("system", "user", {}, ORDER).data["from"]


def test_no_backup_is_called_when_the_main_model_answers(providers):
    called = providers({})
    assert ask() == "gemini"
    assert called == ["gemini"]


@pytest.mark.parametrize("status", [429, 500, 503])
def test_the_next_model_answers_when_one_fails(providers, status):
    called = providers({"gemini": status, "gemini-backup": status})
    assert ask() == "groq"
    assert called == ORDER


def test_a_provider_without_a_key_is_skipped(providers, monkeypatch):
    called = providers({})
    for name in ("gemini", "gemini-backup"):
        monkeypatch.setattr(llm.PROVIDERS[name], "key", "")
    assert ask() == "groq"
    assert called == ["groq"]


def test_an_error_is_raised_when_all_models_fail(providers):
    providers({name: 503 for name in ORDER})
    with pytest.raises(llm.LLMUnavailable):
        ask()


def test_the_log_says_why_a_model_failed(providers, caplog):
    providers({"gemini": 429})
    ask()
    assert "gemini failed: 429 daily limit is used up" in caplog.text

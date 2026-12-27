import json

import httpx
import pytest

from app import llm

ORDER = ["gemini", "groq"]


@pytest.fixture
def providers(monkeypatch):
    """Answer the calls to both providers here, and remember which models were called."""
    called = []

    def prepare(**status_codes):
        def handle(request: httpx.Request) -> httpx.Response:
            model = json.loads(request.content)["model"]
            called.append(model)
            name = next(name for name in ORDER if llm.PROVIDERS[name].model == model)
            message = {"content": json.dumps({"from": name})}
            return httpx.Response(status_codes[name], json={"choices": [{"message": message}]})

        monkeypatch.setattr(llm, "client", httpx.Client(transport=httpx.MockTransport(handle)))
        for name in ORDER:
            monkeypatch.setattr(llm.PROVIDERS[name], "key", "test-key")
        return called

    return prepare


def ask():
    return llm.ask("system", "user", {}, ORDER).data["from"]


def test_the_backup_is_not_called_when_the_main_model_answers(providers):
    called = providers(gemini=200, groq=200)
    assert ask() == "gemini"
    assert len(called) == 1


@pytest.mark.parametrize("status", [429, 500, 503])
def test_the_backup_answers_when_the_main_model_fails(providers, status):
    providers(gemini=status, groq=200)
    assert ask() == "groq"


def test_a_provider_without_a_key_is_skipped(providers, monkeypatch):
    called = providers(gemini=200, groq=200)
    monkeypatch.setattr(llm.PROVIDERS["gemini"], "key", "")
    assert ask() == "groq"
    assert len(called) == 1


def test_an_error_is_raised_when_both_fail(providers):
    providers(gemini=503, groq=429)
    with pytest.raises(llm.LLMUnavailable):
        ask()

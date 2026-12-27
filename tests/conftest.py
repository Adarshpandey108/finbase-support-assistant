import json

import pytest

from app import llm
from app.answer import Assistant
from app.config import INDEX_FOLDER, KNOWN_ISSUES, MODEL_FOLDER, PDF_FOLDER
from app.search import Search
from ingest.chunk import load_documents


@pytest.fixture(scope="session")
def chunks():
    """All chunks, made fresh from the PDFs."""
    wrong_sections = json.loads(KNOWN_ISSUES.read_text())["wrong_section"]
    return {chunk.id: chunk for chunk in load_documents(PDF_FOLDER, wrong_sections)[1]}


@pytest.fixture(scope="session")
def search():
    return Search(INDEX_FOLDER, MODEL_FOLDER)


@pytest.fixture
def fake_llm(monkeypatch):
    """Replace the LLM with prepared replies, and remember what it was asked."""
    asked = []

    def prepare(*replies):
        waiting = list(replies)

        def ask(system, user, schema, order):
            asked.append(user)
            reply = waiting.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return llm.LLMReply(reply, "fake-model", 10, 5)

        monkeypatch.setattr(llm, "ask", ask)
        return asked

    return prepare


@pytest.fixture
def assistant(search):
    return Assistant(search)

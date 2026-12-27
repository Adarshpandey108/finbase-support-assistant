import pytest
from fastapi.testclient import TestClient

from app import main

QUESTION = "What is the minimum monthly income for a salaried personal loan?"
ANSWER = {
    "status": "answered",
    "disagreements": [],
    "points": [{"text": "You need at least Rs. 25,000 a month.", "sources": [1]}],
}


@pytest.fixture
def api():
    main.cache.clear()
    main.visits.clear()
    return TestClient(main.app)


def test_ask(api, fake_llm):
    fake_llm(ANSWER)
    body = api.post("/api/ask", json={"question": QUESTION}).json()
    assert body["points"] == [{"text": "You need at least ₹25,000 a month.", "sources": [1]}]
    assert body["sources"][0]["document"] == "Personal Loans"


def test_same_question_is_answered_from_the_cache(api, fake_llm):
    asked = fake_llm(ANSWER)
    for question in (QUESTION, f" {QUESTION.upper()} "):
        assert api.post("/api/ask", json={"question": question}).json()["status"] == "answered"
    assert len(asked) == 1


def test_log_does_not_contain_the_question(api, fake_llm, caplog):
    fake_llm(ANSWER)
    with caplog.at_level("INFO", logger="finbase"):
        api.post("/api/ask", json={"question": f"{QUESTION} My card is 4111 1111 1111 1111"})
    assert "answered" in caplog.text
    assert "4111" not in caplog.text


@pytest.mark.parametrize("question", ["", "a", "x" * 501])
def test_empty_and_very_long_questions_are_refused(api, question):
    assert api.post("/api/ask", json={"question": question}).status_code == 422


def test_one_visitor_cannot_use_up_the_quota(api, fake_llm):
    fake_llm(ANSWER)
    codes = [
        api.post("/api/ask", json={"question": QUESTION}).status_code
        for _ in range(main.QUESTIONS_PER_MINUTE + 1)
    ]
    assert codes[-2:] == [200, 429]


def test_the_pdfs_can_be_opened(api):
    for document in api.get("/api/documents").json():
        assert api.get(document["link"]).headers["content-type"] == "application/pdf"

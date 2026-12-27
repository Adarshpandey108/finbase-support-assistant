import pytest

from evaluation.run import has_all, load_questions
from evaluation.search import average, measure


def test_the_expected_facts_of_all_questions_are_in_the_pdfs(search):
    places = [{**chunk, **copy} for chunk in search.chunks for copy in [{}, *chunk.get("copies", [])]]
    for question in load_questions():
        for fact in question.get("evidence", []):
            assert any(has_all(place["text"], fact) for place in places), (question["id"], fact)


def test_finds_the_facts_for_the_tuning_questions(search):
    def find(question):
        return [f"{hit.title}\n{hit.text}" for hit in search.find(question)]

    result = average([measure(find, q) for q in load_questions("tune") if q.get("evidence")])
    assert result["found"] >= 0.95, f"missed: {result['missed']}"


@pytest.mark.parametrize(
    "question, section, page, text",
    [
        ("What does PAY-ERR-1203 mean?", "Section 12", 5, "PAY-ERR-1203 | Response Code: U69"),
        ("explain clause pl-reg-042", "FAQ Q042", 16, "1.5% of the outstanding principal"),
    ],
)
def test_a_code_leads_to_the_copy_that_has_it(search, question, section, page, text):
    first = search.find(question)[0]
    assert (first.section, first.page) == (section, page)
    assert text in first.text


def test_the_llm_sees_the_clause_that_was_asked_for(search):
    assert search.find("What does clause PL-REG-042 say?")[0].title.endswith("(Clause PL-REG-042)")
    assert "Clause" not in search.find("What is the foreclosure charge after 26 months?")[0].title


def test_scores_alone_cannot_tell_if_a_question_has_an_answer(search):
    """The reason the LLM decides this and not a cut-off: the made-up card scores higher."""
    best = lambda question: max(hit.score for hit in search.find(question))
    made_up = best("What is the annual fee of the FinBase Platinum credit card?")
    real = best("Someone used my account without permission 5 days ago. How much can I lose?")
    assert made_up > real

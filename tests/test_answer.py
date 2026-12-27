from app.llm import LLMUnavailable

LOAN = "What is the charge to close my personal loan after 26 months?"


def draft(text, sources=(1,), status="answered"):
    return {"status": status, "points": [{"text": text, "sources": list(sources)}], "differs": False}


def test_answer_gets_its_sources_from_the_index(assistant, fake_llm):
    fake_llm(draft("The charge is Rs. 1.5% of the outstanding principal plus 18% GST."))
    reply = assistant.reply(LOAN)
    assert reply.status == "answered"
    assert reply.sources[0]["document"] == "Personal Loans"
    assert reply.sources[0]["link"].startswith("/pdfs/sample_5.pdf#page=")


def test_a_number_that_is_not_in_the_source_is_never_shown(assistant, fake_llm):
    asked = fake_llm(draft("The charge is 9% of the principal."), draft("The charge is 9%."))
    reply = assistant.reply(LOAN)
    assert reply.status == "unconfirmed"
    assert reply.points == []
    assert "9" in asked[1], "the second try has to say what was wrong"


def test_second_try_can_fix_the_answer(assistant, fake_llm):
    fake_llm(draft("The charge is 9%."), draft("The charge is 1.5% of the outstanding principal."))
    reply = assistant.reply(LOAN)
    assert reply.status == "answered"
    assert reply.llm_calls == 2


def test_a_source_number_that_does_not_exist_is_refused(assistant, fake_llm):
    fake_llm(draft("The charge is 1.5%.", sources=[40]), draft("The charge is 1.5%.", sources=[40]))
    assert assistant.reply(LOAN).status == "unconfirmed"


def test_not_offered_needs_a_source_that_says_so(assistant, fake_llm):
    fake_llm(draft("FinBase does not offer home loans.", status="not_offered"))
    assert assistant.reply("What is the interest rate on a FinBase home loan?").status == "not_found"

    fake_llm(draft("No, FinBase does not offer Bitcoin.", status="not_offered"))
    assert assistant.reply("Can I buy Bitcoin on FinBase?").status == "not_offered"


def test_unrelated_question_does_not_use_the_llm(assistant, fake_llm):
    asked = fake_llm({"question": "Write a poem about the moon."})
    reply = assistant.reply("Write a poem about the moon.")
    assert reply.status == "not_found"
    assert len(asked) == 1, "only the rewriting is allowed, not the answer"


def test_follow_up_is_searched_as_a_full_question(assistant, fake_llm):
    asked = fake_llm({"question": LOAN}, draft("The charge is 1.5% of the outstanding principal."))
    history = [{"question": "Can I close my personal loan early?", "answer": "Yes, after 6 months."}]
    reply = assistant.reply("and after 26 months?", history)
    assert reply.searched_for == LOAN
    assert "Can I close my personal loan early?" in asked[0]
    assert reply.sources[0]["document"] == "Personal Loans"


def test_sections_are_still_shown_when_no_llm_is_available(assistant, fake_llm):
    fake_llm(LLMUnavailable())
    reply = assistant.reply(LOAN)
    assert reply.status == "unavailable"
    assert len(reply.sources) == 3

import pytest

from app.llm import LLMUnavailable

LOAN = "What is the charge to close my personal loan after 26 months?"
STAMP_DUTY = "What is the stamp duty charge on a personal loan?"


def draft(text, sources=(1,), status="answered", disagreements=()):
    points = [{"text": text, "sources": list(sources)}] if text else []
    return {"status": status, "disagreements": list(disagreements), "points": points}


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


def test_a_source_without_the_number_is_dropped(assistant, fake_llm):
    question = "What is the annual fee of the Luxe card?"
    sections = [hit.section for hit in assistant.search.find(question)]
    luxe, metal = sections.index("Section 1.2") + 1, sections.index("Section 1.3") + 1
    fake_llm(draft("The annual fee is Rs. 999 + 18% GST.", sources=[luxe, metal]))
    assert [source["section"] for source in assistant.reply(question).sources] == ["Section 1.2"]


EXCLUSIONS = "Which services does FinBase not offer?"


@pytest.mark.parametrize(
    "text, status",
    [
        ("No, FinBase does not offer Bitcoin wallets.", "not_offered"),
        ("No, you cannot join a chit fund through FinBase.", "not_offered"),
        ("No, FinBase does not offer loans against agricultural land.", "not_offered"),
        ("No, FinBase does not offer crypto trading.", "not_offered"),
        ("FinBase does not offer car insurance.", "not_found"),
        ("No, FinBase does not provide home loans.", "not_found"),
        ("FinBase does not offer loans against gold jewellery.", "not_found"),
        ("FinBase does not offer Public Provident Fund (PPF) accounts.", "not_found"),
        ("No, FinBase does not offer the Sukanya Samriddhi scheme.", "not_found"),
        ("No, FinBase does not offer digital wallets.", "not_found"),
    ],
)
def test_not_offered_needs_a_source_that_says_so_about_the_same_product(assistant, fake_llm, text, status):
    source = [hit.section for hit in assistant.search.find(EXCLUSIONS)].index("Section 22") + 1
    fake_llm(draft(text, sources=[source], status="not_offered"))
    assert assistant.reply(EXCLUSIONS).status == status


def test_not_offered_also_works_in_hindi(assistant, fake_llm):
    in_english = "Can I buy Bitcoin on FinBase?"
    source = [hit.section for hit in assistant.search.find(in_english)].index("Section 22") + 1
    fake_llm({"question": in_english}, draft("नहीं, फिनबेस पर बिटकॉइन नहीं मिलता।", [source], "not_offered"))
    assert assistant.reply("क्या मैं फिनबेस पर बिटकॉइन खरीद सकता हूँ?").status == "not_offered"


def test_an_unsupported_refusal_is_also_found_in_a_normal_answer(assistant, fake_llm):
    fake_llm(draft("No, FinBase does not offer home loans."))
    assert assistant.reply("Do you have home loans?").status == "not_found"

    question = "Does the Neo card have airport lounge access?"
    source = [hit.section for hit in assistant.search.find(question)].index("Section 1.1") + 1
    fake_llm(draft("No, FinBase does not offer lounge access on the Neo card.", sources=[source]))
    assert assistant.reply(question).status == "answered"


def test_both_versions_are_shown_when_the_documents_disagree(assistant, fake_llm):
    asked = fake_llm(draft("", disagreements=[1]))
    reply = assistant.reply(STAMP_DUTY)
    assert "1. Only about the stamp duty" in asked[0]
    assert reply.status == "answered"
    assert "₹150 to ₹400" in reply.conflicts[0]["text"] and "₹150 to ₹350" in reply.conflicts[0]["text"]
    assert {source["section"] for source in reply.sources} == {"Section 4.2", "Section 21"}


def test_the_llm_cannot_quietly_give_only_one_version(assistant, fake_llm):
    fake_llm(draft("Stamp duty is Rs. 150 to Rs. 400.", sources=[1]))
    reply = assistant.reply(STAMP_DUTY)
    assert len(reply.points) == 1
    assert "₹150 to ₹350" in reply.conflicts[0]["text"]


def test_a_point_without_a_source_is_not_shown_next_to_a_disagreement(assistant, fake_llm):
    fake_llm(draft("The charge is waived for you.", sources=[], disagreements=[1]))
    reply = assistant.reply(STAMP_DUTY)
    assert reply.points == []
    assert len(reply.conflicts) == 1


def test_greetings_do_not_use_the_llm(assistant, fake_llm):
    asked = fake_llm()
    assert assistant.reply("Hi!").message.startswith("Hello")
    assert assistant.reply("ok, thank you").message.startswith("You are welcome")
    assert assistant.reply("Who are you?").message.startswith("I answer questions about FinBase")
    assert asked == []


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


def test_an_earlier_question_without_an_answer_is_marked(assistant, fake_llm):
    asked = fake_llm({"question": STAMP_DUTY}, draft("", disagreements=[1]))
    assistant.reply(STAMP_DUTY, [{"question": LOAN, "answer": ""}])
    assert "Assistant: (no answer)" in asked[0]


def test_the_llm_is_told_when_the_customer_does_not_write_in_english(assistant, fake_llm):
    asked = fake_llm({"question": LOAN}, draft("Charge 1.5% hai."), draft("The charge is 1.5%."))
    history = [{"question": "Can I close my personal loan early?", "answer": "Yes, after 6 months."}]
    assistant.reply("aur 26 mahine baad kitna charge hai?", history)
    assistant.reply(LOAN)
    assert "Write every point in Hinglish" in asked[1]
    assert "Write every point in" not in asked[2]


def test_sections_are_still_shown_when_no_llm_is_available(assistant, fake_llm):
    fake_llm(LLMUnavailable())
    reply = assistant.reply(LOAN)
    assert reply.status == "unavailable"
    assert len(reply.sources) == 3

import json
import re

import pymupdf
import pytest

from app.config import KNOWN_ISSUES, PDF_FOLDER
from app.text import numbers
from ingest.chunk import DOCUMENTS, Chunk, _merge_copies, table_lines
from ingest.read_pdf import _clean


def digits(amounts):
    return {re.sub(r"\D", "", amount) for amount in amounts}


@pytest.mark.parametrize(
    "raw, clean",
    [
        ("₹1,00,0 + Interest", "₹1,000 + Interest"),  # as printed in the loan fee table
        ("₹5,00,0", "₹5,000"),
        ("₹1,00,000", "₹1,00,000"),
        ("₹50,00,000 per booking", "₹50,00,000 per booking"),
        ("**0.50% p.a.** via `support@finbase.com`", "0.50% p.a. via support@finbase.com"),
    ],
)
def test_clean(raw, clean):
    assert _clean(raw) == clean


@pytest.mark.parametrize("filename", DOCUMENTS)
def test_no_amount_is_lost_or_invented(filename, chunks):
    doc = DOCUMENTS[filename][0]
    with pymupdf.open(PDF_FOLDER / filename) as pdf:
        raw = " ".join(page.get_text() for page in pdf)
    text = " ".join(chunk.text for chunk in chunks.values() if chunk.doc == doc)

    assert digits(re.findall(r"₹[\d,]+", text)) == digits(re.findall(r"\bI(\d[\d,]*)", raw))
    assert not re.search(r"\bI\d", text), "a rupee sign was left as the letter I"


@pytest.mark.parametrize("doc", [doc for doc, _ in DOCUMENTS.values()])
def test_100_faqs_become_10(doc, chunks):
    faqs = [chunk for chunk in chunks.values() if re.fullmatch(rf"{doc}-faq-\d+", chunk.id)]
    clauses = {faq.clause for faq in faqs} | {copy["clause"] for faq in faqs for copy in faq.copies}
    assert len(faqs) == 10
    assert len(clauses) == 100


def test_faqs_point_to_the_section_that_has_their_numbers(chunks):
    """This is the check that found the four loan FAQs with a wrong section number."""
    only_in_faq = {"18", "100", "400000"}  # "18% GST", "100% free" and an example amount
    for chunk in chunks.values():
        cited = re.search(r"Section (\d+(?:\.\d)?)", chunk.text)
        if not re.search(r"-faq-\d", chunk.id) or not cited:
            continue
        section = re.compile(rf"Section {re.escape(cited[1])}(\.\d)?")
        texts = [c.text for c in chunks.values() if c.doc == chunk.doc and section.fullmatch(c.section)]
        missing = numbers(chunk.text) - numbers(" ".join(texts)) - {cited[1]} - only_in_faq
        assert not missing, f"{chunk.id} cites Section {cited[1]}, which does not have {missing}"


def test_known_contradictions_still_fit_the_text(chunks):
    for issue in json.loads(KNOWN_ISSUES.read_text())["contradictions"]:
        text = " ".join(f"{chunks[name].section} {chunks[name].text}" for name in issue["chunks"])
        named = numbers(" ".join(re.findall(r"(?:Section|FAQ) \S+", issue["note"])))
        assert numbers(issue["note"]) - named <= numbers(text), issue["note"]


def test_copies_are_merged_only_when_all_amounts_are_equal():
    def section(number, fee):
        text = f"• Rule {number}.1: The fee is ₹{fee} under code CC-SEC-{number}01."
        return Chunk(f"cards-{number}", "cards", f"Section {number}", f"Rules {number}", 1, text)

    merged = _merge_copies([section(4, 50), section(5, 50), section(6, 75)])
    assert [chunk.section for chunk in merged] == ["Section 4", "Section 6"]
    assert [copy["section"] for copy in merged[0].copies] == ["Section 5"]


def test_table_cut_by_a_page_break_is_joined_again(chunks):
    section_5 = next(c for c in chunks["payments-4"].copies if c["section"] == "Section 5")
    assert "PAY-ERR-501 | Response Code: U16" in section_5["text"]
    assert "PAY-ERR-504 | Response Code: U88" in section_5["text"]


def test_table_rows_keep_their_column_names():
    rows = [["Fee", "Neo", "Luxe"], ["Late fee", "₹400", "₹500"]]
    assert table_lines(rows) == ["Late fee | Neo: ₹400 | Luxe: ₹500"]


def test_facts_that_are_only_in_the_faq_notes_are_kept(chunks):
    assert "within 30 days of statement generation" in chunks["cards-faq-notes"].text

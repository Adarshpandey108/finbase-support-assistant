"""Split the policies into sections and FAQs, and keep each repeated text only once."""

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ingest.read_pdf import Block, read_pdf

DOCUMENTS = {
    "sample_1.pdf": ("deposits", "Fixed Deposits & Wealth"),
    "sample_2.pdf": ("payments", "Payments & UPI"),
    "sample_3.pdf": ("cards", "Credit Cards"),
    "sample_4.pdf": ("savings", "Savings Account"),
    "sample_5.pdf": ("loans", "Personal Loans"),
    "sample_6.pdf": ("kyc", "KYC & Security"),
}

# Four loan FAQs quote a rule but name the wrong section for it. test_chunks.py checks that
# every other FAQ points to a section that really has the numbers it quotes.
WRONG_SECTION = {
    "loans-faq-1": ("4.2", "6.2"),
    "loans-faq-2": ("4.2", "6.2"),
    "loans-faq-3": ("4.2", "6.2"),
    "loans-faq-4": ("4.1", "6.1"),
}

CODE = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)*-\d{3,}\b")  # PL-REG-041, PAY-ERR-1203


@dataclass
class Chunk:
    id: str
    doc: str
    section: str  # "Section 6.2" or "FAQ Q001"
    title: str
    page: int
    text: str
    parent: str = ""  # title of the main section, for sub-sections
    note: str = ""
    clause: str = ""  # reference code of an FAQ, such as PL-REG-001
    copies: list[dict] = field(default_factory=list)  # other places in the PDF with the same text


def load_documents(folder: Path) -> tuple[list[dict], list[Chunk]]:
    documents, chunks = [], []
    for filename, (doc, name) in DOCUMENTS.items():
        blocks = read_pdf(folder / filename)
        documents.append({"id": doc, "name": name, "file": filename, **_front_page(blocks)})
        chunks += split(doc, blocks)
    return documents, chunks


def split(doc: str, blocks: list[Block]) -> list[Chunk]:
    first = next(i for i, b in enumerate(blocks) if b.text.startswith("Section 1:"))
    about = "\n".join(b.text for b in blocks[:first] if not re.match(r"• \[|Table of Contents", b.text))
    chunks = [Chunk(f"{doc}-about", doc, "Front page", "About this document", 1, about)]

    faqs_at = next(i for i, b in enumerate(blocks) if "FAQ Directory (Items" in b.text)
    annex_at = next((i for i, b in enumerate(blocks) if re.match(r"Section [A-Z]+-EXT", b.text)), len(blocks))
    chunks += _merge_copies(_sections(doc, blocks[first:faqs_at] + blocks[annex_at:]))
    chunks += _faqs(doc, blocks[faqs_at + 1 : annex_at])
    return chunks


def _front_page(blocks: list[Block]) -> dict:
    lines = [b.text for b in blocks[:12]]
    value = lambda label: next(line.split(": ", 1)[1] for line in lines if line.startswith(label))
    return {"title": lines[0], "code": value("Document Code"), "effective": value("Effective Date")}


def _sections(doc: str, blocks: list[Block]) -> list[Chunk]:
    """One chunk for each section, or for each sub-section where a section has them."""
    chunks: list[Chunk] = []
    main_number = main_title = ""
    for block in blocks:
        if block.kind in ("section", "heading"):
            number, title = re.match(r"(?:Section )?([\w.-]+?):? (.+)", block.text).groups()
            if block.kind == "section":
                main_number, main_title = number, title
            parent = main_title if number.startswith(f"{main_number}.") else ""
            chunks.append(Chunk(f"{doc}-{number}", doc, f"Section {number}", title, block.page, "", parent))
        elif block.kind == "table":
            chunks[-1].text += "".join(f"{line}\n" for line in table_lines(block.rows))
        else:
            chunks[-1].text += f"{block.text}\n"

    for chunk in chunks:
        chunk.text = chunk.text.strip()
    return [chunk for chunk in chunks if chunk.text]


def table_lines(rows: list[list[str]]) -> list[str]:
    """Write every row with its column names, so a row still makes sense on its own."""
    header, *body = rows
    return [
        " | ".join([row[0]] + [f"{name}: {cell}" for name, cell in zip(header[1:], row[1:])])
        for row in body
    ]


def _merge_copies(chunks: list[Chunk]) -> list[Chunk]:
    """Most operational sections are the same page of text again with a new section number.

    Two sections count as copies only if everything except their own section number and
    reference codes is equal. A copy with a different fee or limit stays a separate chunk.
    """
    kept: dict[tuple, Chunk] = {}
    for chunk in chunks:
        number = chunk.section.removeprefix("Section ")
        text = CODE.sub("CODE", re.sub(rf"\b{re.escape(number)}\.(\d)", r"#.\1", chunk.text))
        key = (re.sub(r" \d+$", "", chunk.title), text)
        if key in kept:
            copy = {"section": chunk.section, "page": chunk.page, "text": chunk.text}
            kept[key].copies.append(copy)
        else:
            kept[key] = chunk
    return list(kept.values())


def _faqs(doc: str, blocks: list[Block]) -> list[Chunk]:
    """Each PDF has 100 FAQs but only 10 different ones."""
    faqs: dict[tuple, Chunk] = {}
    notes: dict[str, int] = {}
    page = blocks[0].page
    total = 0

    for heading, *lines in _group_by_heading(blocks):
        total += 1
        number, question = re.match(r"Q(\d+): (.+?) \([^()]* \d+\)$", heading.text).groups()
        answer, clause = re.match(r"(.+?) \[Reference .*?Clause ([A-Z0-9-]+)\]", lines[0].text).groups()
        for line in lines[1:]:
            notes[line.text] = notes.get(line.text, 0) + 1

        section = f"FAQ Q{number}"
        if (question, answer) in faqs:
            copy = {"section": section, "page": heading.page, "clause": clause}
            faqs[question, answer].copies.append(copy)
        else:
            chunk_id = f"{doc}-faq-{int(number)}"
            faqs[question, answer] = Chunk(
                chunk_id, doc, section, question, heading.page, answer, clause=clause
            )

    for chunk in faqs.values():
        if chunk.id in WRONG_SECTION:
            wrong, right = WRONG_SECTION[chunk.id]
            chunk.text = chunk.text.replace(f"Section {wrong}", f"Section {right}")
            chunk.note = f"The PDF says Section {wrong} here, but the rule is in Section {right}."

    # The lines under each answer are the same in all 100 FAQs, apart from a few that only carry
    # an internal code. Some hold real facts, such as the time limit to dispute a card bill.
    shared = "\n".join(text for text, count in notes.items() if count == total)
    faq_notes = Chunk(f"{doc}-faq-notes", doc, "FAQ notes", "Notes that apply to every FAQ", page, shared)
    return [*faqs.values(), faq_notes]


def _group_by_heading(blocks: list[Block]) -> list[list[Block]]:
    groups: list[list[Block]] = []
    for block in blocks:
        if block.kind == "heading":
            groups.append([block])
        else:
            groups[-1].append(block)
    return groups


def as_dict(chunk: Chunk) -> dict:
    return {key: value for key, value in asdict(chunk).items() if value}

"""Turn a policy PDF into a list of headings, paragraphs and tables, in reading order."""

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

# Helvetica has no rupee sign, so the PDFs draw a black square from ZapfDingbats instead.
# Every PDF library returns that square as the letter "I". Checking the font is safer than
# replacing "I" before a number, because it can never touch a real letter I.
RUPEE_FONT = "ZapfDingbats"

SECTION_FONT = "Helvetica-Bold"
HEADING_FONT = "Helvetica-BoldOblique"
TABLE_TEXT_SIZE = 7.5


@dataclass
class Block:
    kind: str  # title, section, heading, text or table
    page: int
    text: str = ""
    rows: list[list[str]] = field(default_factory=list)


@dataclass
class Span:
    text: str
    font: str
    size: float
    x: float
    y: float


def read_pdf(path: Path) -> list[Block]:
    blocks: list[Block] = []
    with pymupdf.open(path) as pdf:
        for number, page in enumerate(pdf, start=1):
            for block in _read_page(page, number):
                if not _continues(blocks, block):
                    blocks.append(block)
                elif block.kind == "table":
                    # A table cut by a page break. The header row may be repeated.
                    header = blocks[-1].rows[0]
                    blocks[-1].rows += [row for row in block.rows if row != header]
                else:
                    blocks[-1].text += " " + block.text
    return blocks


def _read_page(page, number: int) -> list[Block]:
    lines = _lines(page)
    found: list[tuple[float, Block]] = []

    has_table = any(line[0].size == TABLE_TEXT_SIZE for line in lines)
    tables = page.find_tables().tables if has_table else []
    for table in tables:
        rows = [[_cell_text(lines, cell) for cell in row.cells] for row in table.rows]
        found.append((table.bbox[1], Block("table", number, rows=rows)))

    loose = []
    for line in lines:
        x, y = line[0].x, line[0].y
        if any(_inside(x, y, table.bbox) for table in tables):
            continue
        if line[0].size == TABLE_TEXT_SIZE:
            loose.append(line)
            continue
        text = _clean("".join(span.text for span in line))
        if text:
            found.append((y, Block(_kind(line[0]), number, text)))

    for half in (True, False):
        row = [line for line in loose if (line[0].y < page.rect.height / 2) == half]
        if row:
            found.append((row[0][0].y, Block("table", number, rows=[_loose_row(row)])))

    found.sort(key=lambda item: item[0])
    return [block for _, block in found]


def _lines(page) -> list[list[Span]]:
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = []
            for span in line["spans"]:
                text = span["text"]
                if span["font"] == RUPEE_FONT:
                    text = text.replace("I", "₹")
                # The baseline is used for the position: it is the same for mixed fonts.
                x, y = span["origin"]
                spans.append(Span(text, span["font"], round(span["size"], 1), x, y))
            if spans:
                lines.append(spans)
    return lines


def _kind(span: Span) -> str:
    if span.font == SECTION_FONT and span.size >= 16:
        return "title"
    if span.font == SECTION_FONT and span.size >= 12:
        return "section"
    if span.font == HEADING_FONT:
        return "heading"
    return "text"


def _cell_text(lines: list[list[Span]], cell) -> str:
    if cell is None:
        return ""
    parts = ["".join(s.text for s in line if _inside(s.x, s.y, cell)) for line in lines]
    return _clean(" ".join(part for part in parts if part))


def _loose_row(lines: list[list[Span]]) -> list[str]:
    """One table row left alone by a page break. PyMuPDF only finds tables with two rows or more."""
    cells: dict[int, list[str]] = {}
    for line in lines:
        cells.setdefault(round(line[0].x), []).append("".join(span.text for span in line))
    return [_clean(" ".join(cells[x])) for x in sorted(cells)]


def _inside(x: float, y: float, box) -> bool:
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _clean(text: str) -> str:
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"₹[\d,]*\d", lambda m: _indian_commas(m.group()), text)
    return re.sub(r"\s+", " ", text).strip()


def _indian_commas(amount: str) -> str:
    """Write ₹150000 as ₹1,50,000. Two amounts in the PDFs have their commas in the wrong place."""
    digits = re.sub(r"\D", "", amount)
    if len(digits) <= 3:
        return "₹" + digits
    head, tail = digits[:-3], digits[-3:]
    head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return f"₹{head},{tail}"


def _continues(blocks: list[Block], block: Block) -> bool:
    """True if this block is the rest of the previous one and not a new item."""
    if not blocks or blocks[-1].kind != block.kind:
        return False
    if block.kind == "table":
        previous = blocks[-1]
        return previous.page != block.page and len(previous.rows[0]) == len(block.rows[0])
    if block.kind == "text":
        return not re.match(r"•|\d\. |Document Code|Effective Date|Issuing|Classification", block.text)
    if block.kind == "heading":
        return not re.match(r"Q\d{3}:|\d+\.\d+ |Section ", block.text)
    return block.kind == "title"

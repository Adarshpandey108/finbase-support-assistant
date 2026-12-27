"""Find the policy sections that can answer a question."""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import faiss
from rank_bm25 import BM25Okapi

from app.embedder import Embedder
from app.text import WORDS, normalise

KEEP = 5  # sections given to the LLM
KEYWORD_WEIGHT = 0.5  # keyword search did worse on its own, see the README
RANK_CONSTANT = 60  # the usual value for reciprocal rank fusion

CODE = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)*-\d{3,}\b")  # PL-REG-041, PAY-ERR-1203
STOP_WORDS = set(
    "a an the is are was am be been i my me we our you your it its this that and or if of for on in "
    "to at by with from as do does did can could will would how what when which who have has had not".split()
)


@dataclass
class Hit:
    id: str
    doc: str
    section: str
    title: str
    page: int
    text: str
    note: str
    score: float  # cosine similarity with the question, from 0 to 1


class Search:
    def __init__(self, index_folder: Path, model_folder: Path):
        data = json.loads((index_folder / "chunks.json").read_text())
        self.documents = {document["id"]: document for document in data["documents"]}
        self.conflicts = data["conflicts"]
        self.chunks = data["chunks"]
        self.owner = [piece["chunk"] for piece in data["pieces"]]
        self.vectors = faiss.read_index(str(index_folder / "vectors.faiss"))
        self.embedder = Embedder(model_folder)
        self.keywords = BM25Okapi([keywords(piece["text"]) for piece in data["pieces"]])
        self.codes = self._index_codes()

    def find(self, question: str, keep: int = KEEP) -> list[Hit]:
        meaning = self._by_meaning(question)
        points: dict[int, float] = defaultdict(float)
        for weight, scores in ((1, meaning), (KEYWORD_WEIGHT, self._by_keyword(question))):
            best_first = sorted(scores, key=scores.get, reverse=True)
            for place, chunk in enumerate(best_first, start=1):
                points[chunk] += weight / (RANK_CONSTANT + place)

        exact = self._by_code(question)
        best = [chunk for chunk in sorted(points, key=points.get, reverse=True) if chunk not in exact]
        order = [*exact, *best][:keep]
        return [self._hit(chunk, meaning[chunk], exact.get(chunk)) for chunk in order]

    def conflicts_between(self, hits: list[Hit]) -> list[dict]:
        """Known contradictions that one of these sections is part of."""
        found = {hit.id for hit in hits}
        return [conflict for conflict in self.conflicts if found & set(conflict["chunks"])]

    def _by_meaning(self, question: str) -> dict[int, float]:
        scores, rows = self.vectors.search(self.embedder.encode([question]), self.vectors.ntotal)
        return self._best_per_chunk(zip(rows[0].tolist(), scores[0].tolist()))

    def _by_keyword(self, question: str) -> dict[int, float]:
        scores = self.keywords.get_scores(keywords(question)).tolist()
        return {chunk: s for chunk, s in self._best_per_chunk(enumerate(scores)).items() if s > 0}

    def _best_per_chunk(self, scored_rows) -> dict[int, float]:
        best: dict[int, float] = {}
        for row, score in scored_rows:
            chunk = self.owner[row]
            best[chunk] = max(score, best.get(chunk, score))
        return best

    def _by_code(self, question: str) -> dict[int, dict]:
        """Chunks for codes such as PAY-ERR-1203, with the copy of the section that has the code."""
        found = [self.codes.get(code) for code in CODE.findall(question.upper())]
        return {chunk: place for chunk, place in filter(None, found)}

    def _index_codes(self) -> dict[str, tuple[int, dict]]:
        codes = {}
        for number, chunk in enumerate(self.chunks):
            for place in [chunk, *chunk.get("copies", [])]:
                for code in CODE.findall(f"{place.get('clause', '')} {place.get('text', '')}"):
                    codes.setdefault(code, (number, place))
        return codes

    def _hit(self, number: int, score: float, place: dict | None) -> Hit:
        chunk = self.chunks[number]
        title = chunk["title"]
        if place and "clause" in place:  # found by its code, so the LLM has to see the code too
            title += f" (Clause {place['clause']})"
        place = {**chunk, **(place or {})}
        return Hit(
            id=chunk["id"],
            doc=chunk["doc"],
            section=place["section"],
            title=title,
            page=place["page"],
            text=place["text"],
            note=chunk.get("note", ""),
            score=round(score, 3),
        )


def keywords(text: str) -> list[str]:
    words = [word for word in WORDS.findall(normalise(text)) if word not in STOP_WORDS]
    return [re.sub(r"(?<=[a-z]{3})s$", "", word) for word in words]  # charges -> charge

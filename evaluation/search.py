"""Compare ways to search, without any LLM: python -m evaluation.search

Four numbers are measured on the questions that have an answer in the PDFs:
- found:     share of the needed facts that are somewhere in the top 5 results (recall@5)
- mrr:       1 for a right result in first place, 1/2 for second place, and so on (mean reciprocal rank)
- precision: share of the results that have a needed fact (precision@5)
- unique:    the same, but a copy of a better result does not count, because the PDFs repeat a lot

Add "sizes" to also try other piece sizes and overlaps in the plain setup.
Add "extra" to also try a re-ranker and a second embedding model. That needs: pip install fastembed
"""

import json
import sys
from difflib import SequenceMatcher

import numpy as np

from app.config import INDEX_FOLDER, MODEL_FOLDER
from app.search import KEEP, Search
from app.text import normalise
from evaluation.plain import PlainAssistant
from evaluation.run import FOLDER, evidence_found, has_all, load_questions, repair

MEASURES = ("found", "mrr", "precision", "unique")


class Variants:
    def __init__(self):
        self.search = Search(INDEX_FOLDER, MODEL_FOLDER)
        self.plain = PlainAssistant([])
        self.vectors = self.search.vectors.reconstruct_n(0, self.search.vectors.ntotal)
        owner = self.search.owner
        self.first_rows = [row for row in range(len(owner)) if row == 0 or owner[row] != owner[row - 1]]

    def plain_setup(self, question: str) -> list[str]:
        return [repair(hit["text"]) for hit in self.plain.find(question, KEEP)]

    def plain_setup_more_text(self, question: str) -> list[str]:
        return [repair(hit["text"]) for hit in self.plain.find(question, 3 * KEEP)]

    def whole_sections(self, question: str) -> list[str]:
        scores = self.vectors[self.first_rows] @ self.search.embedder.encode([question])[0]
        return self._texts(np.argsort(-scores)[:KEEP].tolist())

    def rows_and_bullets(self, question: str) -> list[str]:
        return self._best(self.search._by_meaning(question))

    def keywords_only(self, question: str) -> list[str]:
        return self._best(self.search._by_keyword(question))

    def live(self, question: str, keep: int = KEEP) -> list[str]:
        return [f"{hit.title}\n{hit.text}" for hit in self.search.find(question, keep)]

    def live_one_document(self, question: str) -> list[str]:
        hits = self.search.find(question, len(self.search.chunks))
        return [f"{hit.title}\n{hit.text}" for hit in hits if hit.doc == hits[0].doc][:KEEP]

    def _best(self, scores: dict[int, float]) -> list[str]:
        return self._texts(sorted(scores, key=scores.get, reverse=True)[:KEEP])

    def _texts(self, chunks: list[int]) -> list[str]:
        return [f"{self.search.chunks[c]['title']}\n{self.search.chunks[c]['text']}" for c in chunks]


def measure(find, question: dict) -> dict:
    texts = find(question.get("standalone", question["question"]))
    facts = evidence_found(question, texts)
    places, passages = [], []
    for place, text in enumerate(texts, start=1):
        fact = next((group for group in question["evidence"] if has_all(text, group)), None)
        if fact:
            places.append(place)
            if not any(SequenceMatcher(None, passage(text, fact[0]), p).ratio() > 0.85 for p in passages):
                passages.append(passage(text, fact[0]))
    return {
        "id": question["id"],
        "set": question["set"],
        "found": sum(facts) / len(facts),
        "mrr": 1 / places[0] if places else 0,
        "precision": len(places) / max(len(texts), 1),
        "unique": len(passages) / max(len(texts), 1),
    }


def passage(text: str, phrase: str) -> str:
    """The words around a fact. Two results with the same ones are copies."""
    text = normalise(text)
    start = text.find(normalise(phrase))
    return text[max(0, start - 60) : start + len(phrase) + 60]


def average(rows: list[dict]) -> dict:
    means = {name: float(np.mean([row[name] for row in rows])) for name in MEASURES}
    missed = [row["id"] for row in rows if row["found"] < 1]
    return {**{name: round(mean, 3) for name, mean in means.items()}, "missed": missed}


def plain_pieces(size: int, overlap: int, keep: int = KEEP):
    plain = PlainAssistant([], size, overlap)
    return lambda question: [repair(hit["text"]) for hit in plain.find(question, keep)]


def reranked(variants: Variants):
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    model = TextCrossEncoder("Xenova/ms-marco-MiniLM-L-6-v2")

    def find(question: str) -> list[str]:
        texts = [f"{hit.title}\n{hit.text}" for hit in variants.search.find(question, 12)]
        scores = list(model.rerank(question, texts))
        return [text for _, text in sorted(zip(scores, texts), reverse=True)][:KEEP]

    return find


def other_embedding_model(variants: Variants):
    from fastembed import TextEmbedding

    model = TextEmbedding("BAAI/bge-small-en-v1.5")
    pieces = json.loads((INDEX_FOLDER / "chunks.json").read_text())["pieces"]
    vectors = np.array(list(model.embed([piece["text"] for piece in pieces])))

    def find(question: str) -> list[str]:
        scores = vectors @ next(iter(model.query_embed(question)))
        return variants._best(variants.search._best_per_chunk(enumerate(scores.tolist())))

    return find


def main() -> None:
    variants = Variants()
    setups = {
        "Plain setup": variants.plain_setup,
        "Plain setup, top 15 instead of top 5": variants.plain_setup_more_text,
        "Cleaned, one vector for each section": variants.whole_sections,
        "Also one vector for each row and bullet": variants.rows_and_bullets,
        "Keyword search alone": variants.keywords_only,
        "Meaning and keywords together (live)": variants.live,
        "Live search, only in the document of the best match": variants.live_one_document,
    }
    sizes = {
        "Plain setup, pieces of 350 characters, top 10": (350, 50, 2 * KEEP),
        "Plain setup, pieces of 1,400 characters": (1400, 200),
        "Plain setup, no overlap": (700, 0),
        "Plain setup, overlap of 200": (700, 200),
    }
    extra = {
        "Live search, then a re-ranker": reranked,
        "Rows and bullets with bge-small-en-v1.5": other_embedding_model,
    }
    order = [*setups, *extra, *sizes]
    if "sizes" in sys.argv:
        setups |= {name: plain_pieces(*values) for name, values in sizes.items()}
    if "extra" in sys.argv:
        setups |= {name: build(variants) for name, build in extra.items()}

    path = FOLDER / "results" / "search.json"
    results = {row["name"]: row for row in json.loads(path.read_text())} if path.exists() else {}
    questions = [q for q in load_questions() if q.get("evidence")]
    for name, find in setups.items():
        measured = [measure(find, question) for question in questions]
        parts = {part: [row for row in measured if part in ("all", row["set"])] for part in ("tune", "final", "all")}
        results[name] = {"name": name, **{part: average(rows) for part, rows in parts.items()}}

    rows = sorted(results.values(), key=lambda row: order.index(row["name"]))
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(rows, indent=1))
    print(f"{' / '.join(MEASURES):52}{'tune':>28}{'final':>28}{'all':>28}")
    for row in rows:
        cells = [
            " / ".join(f"{row[part][name]:.2f}" for name in MEASURES)
            for part in ("tune", "final", "all")
        ]
        print(f"{row['name']:52}" + "".join(f"{cell:>28}" for cell in cells))

    print("\nLive search with fewer or more sections, all questions:")
    for keep in (1, 2, 3, 4, 5, 6, 8):
        result = average([measure(lambda text: variants.live(text, keep), question) for question in questions])
        print(f"top {keep}: {result['found']:.2f}")


if __name__ == "__main__":
    main()

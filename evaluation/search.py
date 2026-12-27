"""Compare ways to search, without any LLM: python -m evaluation.search

Two numbers are measured on the questions that have an answer in the PDFs:
- found: share of the needed facts that are somewhere in the top 5 results (recall@5)
- mrr:   1 for a right result in first place, 1/2 for second place, and so on (mean reciprocal rank)

Add "extra" to also try a re-ranker and a second embedding model. That needs: pip install fastembed
"""

import json
import sys

import numpy as np

from app.config import INDEX_FOLDER, MODEL_FOLDER
from app.search import KEEP, Search
from evaluation.plain import PlainAssistant
from evaluation.run import FOLDER, evidence_found, has_all, load_questions, repair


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

    def live(self, question: str) -> list[str]:
        return [f"{hit.title}\n{hit.text}" for hit in self.search.find(question, KEEP)]

    def _best(self, scores: dict[int, float]) -> list[str]:
        return self._texts(sorted(scores, key=scores.get, reverse=True)[:KEEP])

    def _texts(self, chunks: list[int]) -> list[str]:
        return [f"{self.search.chunks[c]['title']}\n{self.search.chunks[c]['text']}" for c in chunks]


def measure(find, questions: list[dict]) -> dict:
    found, ranks, missed = [], [], []
    for question in questions:
        texts = find(question.get("standalone", question["question"]))
        facts = evidence_found(question, texts)
        found.append(sum(facts) / len(facts))
        places = [i for i, text in enumerate(texts, 1) if any(has_all(text, g) for g in question["evidence"])]
        ranks.append(1 / places[0] if places else 0)
        if not all(facts):
            missed.append(question["id"])
    return {"found": round(float(np.mean(found)), 3), "mrr": round(float(np.mean(ranks)), 3), "missed": missed}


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
    }
    extra = {
        "Live search, then a re-ranker": reranked,
        "Rows and bullets with bge-small-en-v1.5": other_embedding_model,
    }
    order = [*setups, *extra]
    if "extra" in sys.argv:
        setups |= {name: build(variants) for name, build in extra.items()}

    path = FOLDER / "results" / "search.json"
    results = {row["name"]: row for row in json.loads(path.read_text())} if path.exists() else {}
    questions = [q for q in load_questions() if q.get("evidence")]
    for name, find in setups.items():
        parts = {
            part: measure(find, [q for q in questions if part in ("all", q["set"])])
            for part in ("tune", "final", "all")
        }
        results[name] = {"name": name, **parts}

    rows = sorted(results.values(), key=lambda row: order.index(row["name"]))
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(rows, indent=1))
    print(f"{'':42}{'tune':>14}{'final':>14}{'all':>14}")
    for row in rows:  # found / rank
        cells = [f"{row[p]['found']:.2f} / {row[p]['mrr']:.2f}" for p in ("tune", "final", "all")]
        print(f"{row['name']:42}" + "".join(f"{cell:>14}" for cell in cells))

    print("\nLive search with fewer or more sections, all questions:")
    for keep in (1, 2, 3, 4, 5, 6, 8):
        result = measure(lambda q: [f"{hit.title}\n{hit.text}" for hit in variants.search.find(q, keep)], questions)
        print(f"top {keep}: {result['found']:.2f}")


if __name__ == "__main__":
    main()

"""The simplest RAG setup, used as the starting point to compare with.

Cut the PDF text every 700 characters, embed it, take the four closest pieces and ask the LLM.
There is no cleaning, no keyword search and no check of the answer.
"""

import time

import faiss
import numpy as np
import pymupdf

from app import llm
from app.answer import Reply
from app.config import MODEL_FOLDER, PDF_FOLDER
from app.embedder import Embedder
from ingest.chunk import DOCUMENTS

SIZE, OVERLAP, KEEP = 700, 100, 4

PROMPT = """\
You are a customer support assistant for FinBase. Answer the question using only the context.
If the context does not have the answer, set "found" to false."""

SCHEMA = {
    "type": "object",
    "properties": {"found": {"type": "boolean"}, "answer": {"type": "string"}},
    "required": ["found", "answer"],
    "additionalProperties": False,
}


class PlainAssistant:
    def __init__(self, order: list[str], size: int = SIZE, overlap: int = OVERLAP):
        self.order = order
        self.pieces = []
        for filename, (_, name) in DOCUMENTS.items():
            with pymupdf.open(PDF_FOLDER / filename) as pdf:
                for page in pdf:
                    text = page.get_text()
                    for start in range(0, len(text), size - overlap):
                        piece = {"document": name, "page": page.number + 1, "title": ""}
                        self.pieces.append({**piece, "text": text[start : start + size]})
        self.embedder = Embedder(MODEL_FOLDER)
        texts = [piece["text"] for piece in self.pieces]
        vectors = np.vstack([self.embedder.encode(texts[i : i + 32]) for i in range(0, len(texts), 32)])
        self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(vectors)

    def find(self, question: str, keep: int = KEEP) -> list[dict]:
        _, rows = self.index.search(self.embedder.encode([question]), keep)
        return [self.pieces[row] for row in rows[0]]

    def reply(self, question: str, history: list[dict] | None = None) -> Reply:
        started = time.perf_counter()
        hits = self.find(question)
        context = "\n\n".join(hit["text"] for hit in hits)
        earlier = "".join(f"Customer: {t['question']}\nAssistant: {t['answer']}\n" for t in history or [])
        message = f"Context:\n{context}\n\n{earlier}Question: {question}"
        try:
            result = llm.ask(PROMPT, message, SCHEMA, self.order)
        except llm.LLMUnavailable:
            return Reply(status="unavailable")
        found = result.data["found"]
        return Reply(
            status="answered" if found else "not_found",
            points=[{"text": result.data["answer"], "sources": [1, 2, 3, 4]}] if found else [],
            sources=hits,
            model=result.model,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            llm_calls=1,
            seconds=round(time.perf_counter() - started, 2),
        )

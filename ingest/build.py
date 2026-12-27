"""Build the search index from the PDFs: python -m ingest.build"""

import json

import faiss
import numpy as np

from app.config import INDEX_FOLDER, KNOWN_ISSUES, MODEL_FOLDER, PDF_FOLDER
from app.embedder import Embedder
from ingest.chunk import Chunk, as_dict, load_documents


def pieces_of(chunk: Chunk, document: str) -> list[str]:
    """The texts that are searched for one chunk: the whole chunk, then each line of it.

    A fee table has ten rows. As one vector it is only "a table about fees", so a question about
    one row does not match it well. Every row gets its own vector, but the LLM is always given
    the full section. The heading goes in front because a row alone does not say which product
    it is about.
    """
    section = chunk.section if chunk.section.startswith("Section") else "FAQ"
    parent = f"{chunk.parent} > " if chunk.parent else ""
    heading = f"{document} > {parent}{section}: {chunk.title}"
    lines = chunk.text.split("\n")
    texts = [chunk.text] if len(lines) == 1 else [chunk.text, *lines]
    return [f"{heading}\n{text}" for text in texts]


def main() -> None:
    # Mistakes and contradictions in the PDFs, found by reading them. The tests check that the
    # list still fits the text.
    issues = json.loads(KNOWN_ISSUES.read_text())
    documents, chunks = load_documents(PDF_FOLDER, issues["wrong_section"])
    names = {document["id"]: document["name"] for document in documents}

    pieces = [
        {"chunk": number, "text": text}
        for number, chunk in enumerate(chunks)
        for text in pieces_of(chunk, names[chunk.doc])
    ]

    embedder = Embedder(MODEL_FOLDER)
    texts = [piece["text"] for piece in pieces]
    vectors = np.vstack([embedder.encode(texts[i : i + 32]) for i in range(0, len(texts), 32)])

    # A flat index compares the question with every vector. With a few hundred vectors that is
    # exact and takes well under a millisecond, so an approximate index would only lose accuracy.
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)

    INDEX_FOLDER.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(INDEX_FOLDER / "vectors.faiss"))
    data = {
        "documents": documents,
        "conflicts": issues["contradictions"],
        "chunks": [as_dict(chunk) for chunk in chunks],
        "pieces": pieces,
    }
    (INDEX_FOLDER / "chunks.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    print(f"{len(documents)} documents, {len(chunks)} chunks, {len(pieces)} vectors")


if __name__ == "__main__":
    main()

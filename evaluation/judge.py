"""Let another LLM check if the answers are supported: python -m evaluation.judge gemini

The judge is Qwen on Groq. It writes none of the answers, so no model grades its own work.
Add "tune" or "final" to judge only one half of the questions. Finished rows are not judged again.
"""

import json
import sys
import time

from app import llm
from app.config import INDEX_FOLDER
from evaluation.plain import PlainAssistant
from evaluation.run import FOLDER, load_questions, source_name

MODEL = "qwen/qwen3.8-27b"

PROMPT = """\
You check the answers of a bank's support assistant. An answer is a list of points. Each point comes with
the source texts it is based on. For each point, first copy the words from its source texts that it relies
on, then decide if they support it.
- Other wording, a shorter form or another language is fine. Conclusions that follow directly from the
  source are fine too, for example "No" when the customer's salary is below the minimum.
- Source texts can disagree with each other. A point that says what one of them says is supported.
- A point is not supported if it has a different number, a wrong condition, or a fact that is in none of
  its source texts."""

SCHEMA = {
    "type": "object",
    "properties": {
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"source_words": {"type": "string"}, "supported": {"type": "boolean"}},
                "required": ["source_words", "supported"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["points"],
    "additionalProperties": False,
}


def section_texts() -> dict[str, str]:
    data = json.loads((INDEX_FOLDER / "chunks.json").read_text())
    names = {document["id"]: document["name"] for document in data["documents"]}
    texts = {}
    for chunk in data["chunks"]:
        for place in [chunk, *chunk.get("copies", [])]:
            text = f"{chunk['title']}\n{place.get('text', chunk['text'])}"
            texts[source_name({"document": names[chunk["doc"]], "section": place["section"]})] = text
    return texts


def judge(question: dict, row: dict, texts: list[str]) -> list[bool]:
    parts = [f"Question: {question.get('standalone', question['question'])}"]
    for number, (point, cited) in enumerate(zip(row["answer"], row["cited"]), start=1):
        sources = "\n\n".join(texts[n - 1] for n in cited)
        parts.append(f"Point {number}: {point}\n\nSource texts of point {number}:\n{sources}")
    for wait in (0, 20, 40, 60, 60):  # the free plan allows only a few calls a minute
        time.sleep(wait)
        try:
            points = llm.ask(PROMPT, "\n\n".join(parts), SCHEMA, ["judge"]).data["points"]
        except llm.LLMUnavailable:
            continue
        if len(points) == len(row["answer"]):
            return [point["supported"] for point in points]
    raise SystemExit("The judge does not reply. Try again later, finished rows are saved.")


def main() -> None:
    system, *parts = sys.argv[1:]
    groq = llm.PROVIDERS["groq"]
    llm.PROVIDERS["judge"] = llm.Provider("judge", groq.url, groq.key, MODEL, {"reasoning_effort": "none"})
    questions = {question["id"]: question for question in load_questions(*parts)}
    if system == "plain":
        find = PlainAssistant([]).find
        source_texts = lambda row: [piece["text"] for piece in find(row["question"])]
    else:
        sections = section_texts()
        source_texts = lambda row: [sections[name] for name in row["sources"]]

    path = FOLDER / "results" / f"{system}.json"
    rows = json.loads(path.read_text())
    for row in rows:
        if row["id"] in questions and row["answer"] and "supported" not in row:
            row["supported"] = judge(questions[row["id"]], row, source_texts(row))
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
            if not all(row["supported"]):
                print(f"- {row['id']}: {row['supported']} | {' / '.join(row['answer'])}")
    judged = [row["supported"] for row in rows if row["id"] in questions and "supported" in row]
    print(f"{sum(map(all, judged))} of {len(judged)} answers are fully supported by their sources")


if __name__ == "__main__":
    main()

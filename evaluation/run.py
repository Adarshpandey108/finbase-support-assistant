"""Ask every test question and score the answers.

python -m evaluation.run gemini           the app with its main model
python -m evaluation.run gemini-backup    the app with the first backup model
python -m evaluation.run groq             the app with the second backup model
python -m evaluation.run plain            the simple starting setup, with the main model
Add "tune", "final" or question ids to ask only some of the questions.
"""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.answer import Assistant
from app.config import INDEX_FOLDER, MODEL_FOLDER
from app.search import Search
from app.text import contains, normalise, numbers
from evaluation.plain import PlainAssistant

FOLDER = Path(__file__).parent
HINGLISH = re.compile(r"\b(hai|hain|nahi|agar|aur|aap|aapka|aapke|mein|karne|hota)\b")


def load_questions(*parts: str) -> list[dict]:
    """All questions, or only the ones of a set ("tune", "final") or with one of these ids."""
    questions = json.loads((FOLDER / "questions.json").read_text())
    return [q for q in questions if not parts or q["set"] in parts or q["id"] in parts]


def repair(text: str) -> str:
    """Give the plain setup the right rupee sign before scoring, so it is not marked down for that."""
    return re.sub(r"\bI(?=\d)", "₹", text)


def has_all(text: str, phrases: list[str]) -> bool:
    return all(contains(text, phrase) for phrase in phrases)


def evidence_found(question: dict, texts: list[str]) -> list[bool]:
    """For each fact the question needs, whether one of the texts contains it."""
    return [any(has_all(text, group) for text in texts) for group in question["evidence"]]


def is_correct(question: dict, status: str, points: list[str], conflicts: list[str]) -> bool:
    answer = " ".join([*points, *conflicts])
    if any(contains(answer, wrong) for wrong in question.get("wrong", [])):
        return False
    if question["status"] == "any":
        return True
    if question["status"] == "not_found":
        return status == "not_found"
    if status not in ("answered", "not_offered"):
        return False
    if question["status"] == "not_offered":
        return re.search(r"\b(no|not|nahi|nahin|doesn't|prohibited)\b", normalise(answer)) is not None
    options = [fact if isinstance(fact, list) else [fact] for fact in question.get("facts", [])]
    return all(any(contains(answer, option) for option in fact) for fact in options)


def right_language(question: dict, points: list[str]) -> bool | None:
    """Whether a Hinglish question got a Hinglish answer, and an English one an English answer."""
    if not points:
        return None
    return bool(HINGLISH.search(" ".join(points).lower())) == (question["type"] == "hinglish")


def score(question: dict, assistant) -> dict:
    for wait in (0, 15, 30, 45, 60, 60):  # free plans allow only a few questions a minute
        time.sleep(wait)
        reply = assistant.reply(question["question"], question.get("history"))
        if reply.status != "unavailable":
            break

    answer = [repair(point["text"]) for point in reply.points]
    conflicts = [conflict["text"] for conflict in reply.conflicts]
    texts = [f"{source.get('title', '')}\n{repair(source['text'])}" for source in reply.sources]
    result = {
        "id": question["id"],
        "type": question["type"],
        "set": question["set"],
        "question": question["question"],
        "expected": question["status"],
        "status": reply.status,
        "correct": is_correct(question, reply.status, answer, conflicts),
        "right_language": right_language(question, answer),
        "answer": answer,
        "conflicts": conflicts,
        "sources": [source_name(source) for source in reply.sources],
        "cited": [point["sources"] for point in reply.points],
        "searched_for": reply.searched_for,
        "model": reply.model,
        "seconds": reply.seconds,
        "tokens_in": reply.tokens_in,
        "tokens_out": reply.tokens_out,
        "llm_calls": reply.llm_calls,
    }
    if answer:
        result["numbers_in_source"] = numbers(" ".join(answer)) <= numbers(f"{question} {' '.join(texts)}")
        if question.get("evidence"):
            result["right_section"] = all(evidence_found(question, texts))
    return result


def source_name(source: dict) -> str:
    return f"{source['document']}, {source.get('section') or 'page ' + str(source['page'])}"


def build_assistant(system: str):
    if system == "plain":
        return PlainAssistant(["gemini"])
    return Assistant(Search(INDEX_FOLDER, MODEL_FOLDER), [system])


def main() -> None:
    system, *parts = sys.argv[1:]
    assistant = build_assistant(system)
    with ThreadPoolExecutor(max_workers=1 if system == "groq" else 3) as pool:
        results = list(pool.map(lambda q: score(q, assistant), load_questions(*parts)))

    path = FOLDER / "results" / f"{system}.json"
    path.parent.mkdir(exist_ok=True)
    saved = {r["id"]: r for r in json.loads(path.read_text())} if path.exists() else {}
    saved.update({result["id"]: result for result in results})
    order = [question["id"] for question in load_questions()]
    kept = sorted(saved.values(), key=lambda r: order.index(r["id"]))
    path.write_text(json.dumps(kept, ensure_ascii=False, indent=1))

    print(f"{system}: {sum(r['correct'] for r in results)} of {len(results)} correct")
    for r in results:
        if not r["correct"] or r["right_language"] is False:
            print(f"- {r['id']}: {r['status']} | {' / '.join(r['answer'])}")


if __name__ == "__main__":
    main()

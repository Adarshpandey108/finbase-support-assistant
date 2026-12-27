"""Ask every test question and score the answers.

python -m evaluation.run live      the app as it runs online (Groq answers)
python -m evaluation.run backup    the same app when only the backup model answers (Gemini)
python -m evaluation.run plain     the simple starting setup
Add "tune" or "final" to use only one half of the questions.
"""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from pathlib import Path

from app import llm
from app.answer import Assistant, Reply
from app.config import INDEX_FOLDER, MODEL_FOLDER
from app.search import Search
from app.text import contains, normalise
from evaluation.plain import PlainAssistant

FOLDER = Path(__file__).parent
JUDGE_MODEL = "gemini-3.1-flash-lite"  # it writes none of the answers, so it never grades itself

JUDGE = """\
You check the answers of a bank's support assistant. The answer is a list of points, and each point comes
with the source texts it is based on. For each point, decide if its own source texts support it.
- Other wording, a shorter form or another language is fine.
- It is not supported if a number is different, if a condition is wrong, or if it states a fact that is
  in none of its source texts.
- Source texts can disagree with each other. A point that reports what one of them says is supported.
If a point is not supported, write the reason in "problem". Otherwise leave "problem" empty."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"supported": {"type": "boolean"}, "problem": {"type": "string"}},
                "required": ["supported", "problem"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["points"],
    "additionalProperties": False,
}


def load_questions(part: str = "all") -> list[dict]:
    questions = json.loads((FOLDER / "questions.json").read_text())
    return [q for q in questions if part in ("all", q["set"])]


def repair(text: str) -> str:
    """Give the plain setup the right rupee sign before scoring, so it is not marked down for that."""
    return re.sub(r"\bI(?=\d)", "₹", text)


def has_all(text: str, phrases: list[str]) -> bool:
    return all(contains(text, phrase) for phrase in phrases)


def evidence_found(question: dict, texts: list[str]) -> list[bool]:
    """For each fact the question needs, whether one of the texts contains it."""
    return [any(has_all(text, group) for text in texts) for group in question["evidence"]]


def is_correct(question: dict, reply: Reply) -> bool:
    answer = " ".join(point["text"] for point in reply.points)
    if any(contains(answer, wrong) for wrong in question.get("wrong", [])):
        return False
    if question["status"] == "any":
        return True
    if question["status"] == "not_found":
        return reply.status == "not_found"
    if reply.status not in ("answered", "not_offered"):
        return False
    if question["status"] == "not_offered":
        return re.search(r"\b(no|not|nahi|doesn't)\b", normalise(answer)) is not None
    options = [fact if isinstance(fact, list) else [fact] for fact in question.get("facts", [])]
    return all(any(contains(answer, option) for option in fact) for fact in options)


def judge(question: dict, reply: Reply) -> list[dict]:
    parts = [f"Question: {question.get('standalone', question['question'])}"]
    for number, point in enumerate(reply.points, start=1):
        texts = [reply.sources[n - 1] for n in point["sources"]]
        sources = "\n\n".join(f"{source['title']}\n{repair(source['text'])}" for source in texts)
        parts.append(f"Point {number}: {point['text']}\n\nSource texts of point {number}:\n{sources}")
    for wait in (0, 10, 30, 60):
        time.sleep(wait)
        try:
            return llm.ask(JUDGE, "\n\n".join(parts), JUDGE_SCHEMA, ["judge"]).data["points"]
        except llm.LLMUnavailable:
            pass
    return []


def score(question: dict, assistant) -> dict:
    for wait in (0, 15, 30, 45, 60, 60):  # free plans allow only a few questions a minute
        time.sleep(wait)
        reply = assistant.reply(question["question"], question.get("history"))
        if reply.status != "unavailable":
            break

    for point in reply.points:
        point["text"] = repair(point["text"])
    result = {
        "id": question["id"],
        "type": question["type"],
        "set": question["set"],
        "question": question["question"],
        "expected": question["status"],
        "status": reply.status,
        "correct": is_correct(question, reply),
        "answer": [point["text"] for point in reply.points],
        "sources": [f"{s['document']}, {s.get('section', 'page ' + str(s['page']))}" for s in reply.sources],
        "searched_for": reply.searched_for,
        "differs": reply.differs,
        "model": reply.model,
        "seconds": reply.seconds,
        "tokens": reply.tokens_in + reply.tokens_out,
        "llm_calls": reply.llm_calls,
    }
    if reply.points:
        verdicts = judge(question, reply)
        result["grounded"] = all(v["supported"] for v in verdicts) if verdicts else None
        result["problem"] = " ".join(v["problem"] for v in verdicts if not v["supported"])
        if question.get("evidence"):
            texts = [f"{source['title']}\n{repair(source['text'])}" for source in reply.sources]
            result["right_section"] = all(evidence_found(question, texts))
    return result


def build_assistant(system: str):
    if system == "plain":
        return PlainAssistant(["gemini"])
    search = Search(INDEX_FOLDER, MODEL_FOLDER)
    return Assistant(search, ["groq"] if system == "live" else ["gemini"])


def main() -> None:
    system = sys.argv[1]
    part = sys.argv[2] if len(sys.argv) > 2 else "all"
    gemini = llm.PROVIDERS["gemini"]
    llm.PROVIDERS["judge"] = llm.Provider("judge", gemini.url, gemini.key, JUDGE_MODEL, gemini.options)

    assistant = build_assistant(system)
    with ThreadPoolExecutor(max_workers=1 if system == "live" else 3) as pool:
        results = list(pool.map(lambda q: score(q, assistant), load_questions(part)))

    path = FOLDER / "results" / f"{system}.json"
    path.parent.mkdir(exist_ok=True)
    saved = {r["id"]: r for r in json.loads(path.read_text())} if path.exists() else {}
    saved.update({result["id"]: result for result in results})
    order = [question["id"] for question in load_questions()]
    kept = sorted(saved.values(), key=lambda r: order.index(r["id"]))
    path.write_text(json.dumps(kept, ensure_ascii=False, indent=1))

    print(f"{system}: {sum(r['correct'] for r in results)} of {len(results)} correct")
    for r in results:
        if not r["correct"] or r.get("grounded") is False:
            print(f"- {r['id']}: {r['status']} | {' / '.join(r['answer'])} | {r.get('problem', '')}")


if __name__ == "__main__":
    main()

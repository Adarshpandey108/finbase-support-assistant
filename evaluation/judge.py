"""Let another LLM check if the answers are supported by their sources.

python -m evaluation.judge gemini     judges the saved answers of the app ("plain" for the plain setup)
python -m evaluation.judge planted    judges eight false answers, to see if the judge can be trusted

The judge is Qwen on Groq. It writes none of the answers, so no model grades its own work.
Add "tune" or "final" to judge only one half of the questions. Finished rows are not judged again.
"""

import json
import sys
import time

from app import llm
from app.config import INDEX_FOLDER
from evaluation.plain import PlainAssistant
from evaluation.run import FOLDER, load_questions, repair, source_name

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

# False answers. Every number in them is in the cited section or in the question,
# so the number check of the app would let all of them pass.
PLANTED = [
    ("Personal Loans, Section 6.2", "Can I close my loan after 3 months?",
     "Yes, you can close it after 3 months for a charge of 3% of the outstanding principal."),
    ("Personal Loans, Section 6.2", "What is the charge if I close my loan after 26 months?",
     "The foreclosure charge is 3% of the outstanding principal."),
    ("Personal Loans, Section 6.3", "I closed my loan. When will my CIBIL report be updated?",
     "The credit bureaus are updated within 3 business days."),
    ("KYC & Security, Section 3", "Can I show a photocopy of my PAN card?",
     "Yes, a photocopy of the PAN card is accepted for Video KYC."),
    ("KYC & Security, Section 3", "Can I do Video KYC on a Sunday?",
     "Yes, agents are available on Sundays from 9:00 AM to 8:00 PM IST."),
    ("KYC & Security, Section 6", "How do I block all my cards?",
     "Visit your nearest branch and ask the manager to block them."),
    ("Fixed Deposits & Wealth, Section 1", "I am 65. What is the FD rate for 100 days?",
     "The rate for you is 5.50% p.a."),
    ("Fixed Deposits & Wealth, Section 3", "How much TDS is cut from FD interest above ₹40,000?",
     "TDS is deducted at 20%."),
]


def reply_format(fields: dict) -> dict:
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


VERDICT = reply_format({"source_words": {"type": "string"}, "supported": {"type": "boolean"}})


def section_texts() -> dict[str, str]:
    data = json.loads((INDEX_FOLDER / "chunks.json").read_text())
    names = {document["id"]: document["name"] for document in data["documents"]}
    texts = {}
    for chunk in data["chunks"]:
        for place in [chunk, *chunk.get("copies", [])]:
            text = f"{chunk['title']}\n{place.get('text', chunk['text'])}"
            texts[source_name({"document": names[chunk["doc"]], "section": place["section"]})] = text
    return texts


def source_texts(system: str):
    """Returns a function that gives the source texts of a saved answer."""
    if system == "plain":
        find = PlainAssistant([]).find
        return lambda row: [repair(piece["text"]) for piece in find(row["question"])]
    sections = section_texts()
    return lambda row: [sections[name] for name in row["sources"]]


def judge(question: dict, row: dict, texts: list[str]) -> list[bool]:
    parts = [f"Question: {question.get('standalone', question['question'])}"]
    for number, (point, cited) in enumerate(zip(row["answer"], row["cited"]), start=1):
        sources = "\n\n".join(texts[n - 1] for n in cited)
        parts.append(f"Point {number}: {point}\n\nSource texts of point {number}:\n{sources}")
    # One field for each point, so the judge cannot skip a point or add one.
    schema = reply_format({f"point_{number}": VERDICT for number in range(1, len(row["answer"]) + 1)})
    for wait in (0, 20, 40, 60, 60):  # the free plan allows only a few calls a minute
        time.sleep(wait)
        try:
            verdicts = llm.ask(PROMPT, "\n\n".join(parts), schema, ["judge"]).data
            return [verdict["supported"] for verdict in verdicts.values()]
        except llm.LLMUnavailable:
            continue
    raise SystemExit("The judge does not reply. Try again later, finished rows are saved.")


def judge_planted() -> None:
    sections = section_texts()
    caught = 0
    for section, question, claim in PLANTED:
        supported = judge({"question": question}, {"answer": [claim], "cited": [[1]]}, [sections[section]])[0]
        caught += not supported
        print(f"- {'missed' if supported else 'caught'}: {claim}")
    print(f"The judge caught {caught} of {len(PLANTED)} false answers")


def main() -> None:
    system, *parts = sys.argv[1:]
    groq = llm.PROVIDERS["groq"]
    llm.PROVIDERS["judge"] = llm.Provider("judge", groq.url, groq.key, MODEL, {"reasoning_effort": "none"}, seconds=20)
    if system == "planted":
        return judge_planted()

    questions = {question["id"]: question for question in load_questions(*parts)}
    texts = source_texts(system)

    path = FOLDER / "results" / f"{system}.json"
    rows = json.loads(path.read_text())
    for row in rows:
        if row["id"] in questions and row["answer"] and "supported" not in row:
            row["supported"] = judge(questions[row["id"]], row, texts(row))
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
            if not all(row["supported"]):
                print(f"- {row['id']}: {row['supported']} | {' / '.join(row['answer'])}")
    judged = [row["supported"] for row in rows if row["id"] in questions and "supported" in row]
    print(f"{sum(map(all, judged))} of {len(judged)} answers are fully supported by their sources")


if __name__ == "__main__":
    main()

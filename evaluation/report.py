"""Turn the saved results into tables: python -m evaluation.report

Writes results/summary.json for the "How it was tested" page and prints the tables of the README.
The saved answers are scored again, so a fix in the scoring needs no new LLM calls.
"""

import json
import statistics

from evaluation.judge import source_texts
from evaluation.run import FOLDER, evidence_found, is_correct, load_questions, right_language

SYSTEMS = {
    "plain": "Plain setup",
    "gemini": "This app",
    "gemini-backup": "Gemini 3.1 Flash-Lite",
    "groq": "gpt-oss-120b",
    "groq-backup": "gpt-oss-20b",
}

# US dollars for one million tokens, https://ai.google.dev/gemini-api/docs/pricing
PRICED_MODEL, PRICE_IN, PRICE_OUT = "gemini-3.5-flash-lite", 0.30, 2.50

LABELS = {
    "correct": "Correct answers",
    "answered": "Correct when the PDFs have the answer",
    "refused": 'Said "not in the documents" when it is not there',
    "right_section": "Shows the section that has the answer",
    "numbers_in_source": "Every number is in the cited text",
    "supported": "Fully supported by the cited text (LLM judge)",
    "right_language": "In the language of the question",
    "median_seconds": "Median time in seconds",
    "slowest_5_percent": "95% of the answers are faster than, in seconds",
    "llm_calls": "LLM calls for one question",
    "tokens_in": "Input tokens",
    "tokens_out": "Output tokens",
    "dollars_per_1000": "Dollars for 1,000 questions on the paid plan",
}


def share(values) -> dict:
    values = [bool(value) for value in values if value is not None]
    return {"yes": sum(values), "of": len(values)}


def summarise(rows: list[dict]) -> dict:
    seconds = sorted(r["seconds"] for r in rows)
    known_price = all(r["model"] == PRICED_MODEL for r in rows)
    tokens_in, tokens_out = (statistics.mean(r[name] for r in rows) for name in ("tokens_in", "tokens_out"))
    return {
        "correct": share(r["correct"] for r in rows),
        "answered": share(r["correct"] for r in rows if r["expected"] in ("answered", "not_offered")),
        "refused": share(r["status"] == "not_found" for r in rows if r["expected"] == "not_found"),
        "right_section": share(r.get("right_section") for r in rows),
        "numbers_in_source": share(r.get("numbers_in_source") for r in rows),
        "supported": share(all(r["supported"]) if "supported" in r else None for r in rows),
        "right_language": share(r["right_language"] for r in rows),
        "median_seconds": round(statistics.median(seconds), 1),
        "slowest_5_percent": round(seconds[int(len(seconds) * 0.95)], 1),
        "llm_calls": round(statistics.mean(r["llm_calls"] for r in rows), 2),
        "tokens_in": round(tokens_in),
        "tokens_out": round(tokens_out),
        "dollars_per_1000": round((tokens_in * PRICE_IN + tokens_out * PRICE_OUT) / 1000, 2) if known_price else None,
    }


def cell(value) -> str:
    if value is None or value == {"yes": 0, "of": 0}:
        return "not measured"
    return f"{value['yes']} of {value['of']}" if isinstance(value, dict) else str(value)


def main() -> None:
    questions = {question["id"]: question for question in load_questions()}
    systems, answers = {}, {}
    for system, name in SYSTEMS.items():
        path = FOLDER / "results" / f"{system}.json"
        if not path.exists():
            continue
        rows = json.loads(path.read_text())
        texts = source_texts(system)
        for row in rows:
            question = questions[row["id"]]
            row["correct"] = is_correct(question, row["status"], row["answer"], row["conflicts"])
            row["right_language"] = right_language(question, row["answer"])
            if "right_section" in row:
                row["right_section"] = all(evidence_found(question, texts(row)))
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
        answers[system] = {row["id"]: row for row in rows}
        parts = {part: [row for row in rows if row["set"] == part] for part in ("tune", "final")}
        systems[system] = {"name": name, **{part: summarise(r) for part, r in parts.items() if r}}

    def outcome(system: str, question: dict) -> dict | None:
        row = answers.get(system, {}).get(question["id"])
        return row and {name: row[name] for name in ("correct", "answer", "conflicts", "sources")}

    listed = [
        {
            **{name: question[name] for name in ("id", "type", "set", "question")},
            "earlier": [turn["question"] for turn in question.get("history", [])],
            "app": outcome("gemini", question),
            "plain": outcome("plain", question),
        }
        for question in questions.values()
    ]
    search = json.loads((FOLDER / "results" / "search.json").read_text())
    summary = {"systems": systems, "search": search, "questions": listed}
    (FOLDER / "results" / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print_tables(systems, search)


def print_tables(systems: dict, search: list[dict]) -> None:
    for part in ("final", "tune"):
        shown = [system for system in systems.values() if part in system]
        print(f"\n| {part} questions | " + " | ".join(system["name"] for system in shown) + " |")
        print("|---|" + "---|" * len(shown))
        for key, label in LABELS.items():
            values = [system[part][key] for system in shown]
            print(f"| {label} | " + " | ".join(map(cell, values)) + " |")

    print("\n| Search setup | Found | Rank | Precision | Without copies | Found, final |\n|---|---|---|---|---|---|")
    for row in search:
        every = row["all"]
        cells = [f"{every['found']:.0%}", *(f"{every[name]:.2f}" for name in ("mrr", "precision", "unique"))]
        print(f"| {row['name']} | " + " | ".join(cells) + f" | {row['final']['found']:.0%} |")


if __name__ == "__main__":
    main()

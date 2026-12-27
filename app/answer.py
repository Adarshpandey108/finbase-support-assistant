"""Answer one customer question: search, write, check, then attach the sources."""

import re
import time
from dataclasses import asdict, dataclass, field

from app import llm, prompts
from app.search import Hit, Search
from app.text import numbers

ORDER = ["groq", "gemini"]
UNRELATED = 0.2  # below this nothing in the PDFs is even close, so the LLM is not asked
WEAK_MATCH = 0.45  # below this the question is rewritten in plain English and searched again

REFUSAL = re.compile(r"does not (?:offer|provide)|prohibited", re.IGNORECASE)

NOT_FOUND = "I could not find this in FinBase's documents, so I won't guess."
UNCONFIRMED = "I found related sections, but I could not confirm an exact answer from them. Please check them below."
UNAVAILABLE = "The answer writer is busy right now. These are the sections that match your question best."


@dataclass
class Reply:
    status: str  # answered, not_offered, not_found, unconfirmed or unavailable
    message: str = ""
    points: list[dict] = field(default_factory=list)
    differs: bool = False
    sources: list[dict] = field(default_factory=list)
    searched_for: str = ""
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    llm_calls: int = 0
    seconds: float = 0.0


class Assistant:
    def __init__(self, search: Search, order: list[str] = ORDER):
        self.search = search
        self.order = order

    def reply(self, question: str, history: list[dict] | None = None) -> Reply:
        started = time.perf_counter()
        reply = Reply(status="")
        try:
            hits = self._search(question, history or [], reply)
            if max(hit.score for hit in hits) < UNRELATED:
                reply.status, reply.message = "not_found", NOT_FOUND
            else:
                self._write(question, hits, reply)
        except llm.LLMUnavailable:
            hits = self.search.find(reply.searched_for)
            reply.status, reply.message = "unavailable", UNAVAILABLE
            reply.sources = self._sources(hits[:3])
        reply.seconds = round(time.perf_counter() - started, 2)
        return reply

    def _search(self, question: str, history: list[dict], reply: Reply) -> list[Hit]:
        reply.searched_for = question
        if not history:
            hits = self.search.find(question)
            if max(hit.score for hit in hits) >= WEAK_MATCH:
                return hits
        reply.searched_for = self._rewrite(question, history, reply)
        return self.search.find(reply.searched_for)

    def _rewrite(self, question: str, history: list[dict], reply: Reply) -> str:
        turns = [f"Customer: {turn['question']}\nAssistant: {turn['answer']}" for turn in history]
        message = "\n".join([*turns, f"Customer: {question}"])
        return self._ask(prompts.REWRITE, message, prompts.REWRITE_SCHEMA, reply)["question"]

    def _write(self, question: str, hits: list[Hit], reply: Reply) -> None:
        message = self._message(question, hits, reply.searched_for)
        draft = self._ask(prompts.ANSWER, message, prompts.ANSWER_SCHEMA, reply)
        asked = numbers(f"{question} {reply.searched_for}")
        problems = find_problems(draft, hits, asked)
        if problems:
            again = f"{message}\n\n{prompts.RETRY.format(problems=problems)}"
            draft = self._ask(prompts.ANSWER, again, prompts.ANSWER_SCHEMA, reply)
            problems = find_problems(draft, hits, asked)

        if problems:
            reply.status, reply.message = "unconfirmed", UNCONFIRMED
            reply.sources = self._sources(hits[:3])
        elif has_no_answer(draft, hits):
            reply.status, reply.message = "not_found", NOT_FOUND
            reply.sources = self._sources(hits[:3])
        else:
            reply.status, reply.differs = draft["status"], draft["differs"]
            self._attach_sources(draft["points"], hits, reply)

    def _message(self, question: str, hits: list[Hit], searched_for: str) -> str:
        sources = "\n\n".join(
            f"[{number}] {self.search.documents[hit.doc]['name']}, {hit.section}: {hit.title}\n{hit.text}"
            for number, hit in enumerate(hits, start=1)
        )
        sources = sources.replace("₹", "Rs. ")  # Gemini sometimes garbles the ₹ sign in its replies
        meaning = f"\n(It means: {searched_for})" if searched_for != question else ""
        return f"Sources:\n\n{sources}\n\nCustomer's question: {question}{meaning}"

    def _ask(self, system: str, user: str, schema: dict, reply: Reply) -> dict:
        result = llm.ask(system, user, schema, self.order)
        reply.model = result.model
        reply.tokens_in += result.tokens_in
        reply.tokens_out += result.tokens_out
        reply.llm_calls += 1
        return result.data

    def _attach_sources(self, points: list[dict], hits: list[Hit], reply: Reply) -> None:
        """Number the sources in the order the answer uses them, with the policy rule before the FAQ."""
        used: list[int] = []
        for point in points:
            for number in sorted(point["sources"], key=lambda n: hits[n - 1].section.startswith("FAQ")):
                if number not in used:
                    used.append(number)
        reply.sources = self._sources([hits[number - 1] for number in used])
        reply.points = [
            {"text": rupee_sign(point["text"]), "sources": sorted({used.index(n) + 1 for n in point["sources"]})}
            for point in points
        ]

    def _sources(self, hits: list[Hit]) -> list[dict]:
        return [
            {
                **asdict(hit),
                "number": number,
                "document": self.search.documents[hit.doc]["name"],
                "link": f"/pdfs/{self.search.documents[hit.doc]['file']}#page={hit.page}",
            }
            for number, hit in enumerate(hits, start=1)
        ]


def has_no_answer(draft: dict, hits: list[Hit]) -> bool:
    named = {number for point in draft["points"] for number in point["sources"]}
    if draft["status"] == "not_found" or not named:
        return True
    # "We do not offer that" is a strong claim, so one of the sources has to say it.
    says_no = any(REFUSAL.search(hits[number - 1].text) for number in named)
    return draft["status"] == "not_offered" and not says_no


def rupee_sign(text: str) -> str:
    return re.sub(r"\bRs\.?\s*(?=\d)", "₹", text)


def find_problems(draft: dict, hits: list[Hit], asked: set[str]) -> str:
    """Check the draft without an LLM: every point needs a real source, and every number in the
    point must be written in one of the sources it names or in the customer's own question."""
    if draft["status"] == "not_found" or not any(point["sources"] for point in draft["points"]):
        return ""
    problems = []
    for point in draft["points"]:
        named = [n for n in point["sources"] if 1 <= n <= len(hits)]
        if not named or len(named) != len(point["sources"]):
            problems.append(f'- "{point["text"]}" does not name a source from the list.')
            continue
        text = " ".join(f"{hits[n - 1].section} {hits[n - 1].title} {hits[n - 1].text}" for n in named)
        unknown = numbers(point["text"]) - numbers(text) - asked
        if unknown:
            listed = ", ".join(sorted(unknown))
            problems.append(f'- "{point["text"]}" has numbers that its sources do not have: {listed}.')
    return "\n".join(problems)

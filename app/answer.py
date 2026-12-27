"""Answer one customer question: search, write, check, then attach the sources."""

import re
import time
from dataclasses import asdict, dataclass, field

from app import llm, prompts
from app.search import Hit, Search, keywords
from app.text import hindi_or_hinglish, numbers

ORDER = ["gemini", "gemini-backup", "groq", "groq-backup"]  # the next one is used when the one before it fails
UNRELATED = 0.2  # below this nothing in the PDFs is even close, so the LLM is not asked
WEAK_MATCH = 0.45  # below this the question is rewritten in plain English and searched again

REFUSAL = re.compile(r"does not (?:offer|provide)|prohibited", re.IGNORECASE)
# The PDFs refuse chit funds, farm loans, crypto and trading tips. These words are in those lines too, but
# sharing only "fund" or "property" with them does not show that FinBase refuses a PPF or a home loan.
GENERAL_WORDS = set(
    keywords(
        "no you we your finbase offer provide service product loan account card against explicitly under section "
        "22 customer support unsupported unavailable daily digital virtual asset exchange wallet facilities fund "
        "scheme property mortgage stock market trading option call advice"
    )
)

GREETING = re.compile(r"(hi+|hello|hey|namaste|good (morning|afternoon|evening))( there)?[\s!.,]*", re.IGNORECASE)
ABOUT = re.compile(r"((who|what) are you|what can (you do|i ask)|(how can you )?help( me)?)[\s!.,?]*", re.IGNORECASE)
THANKS = re.compile(r"(ok(ay)?[\s,]*)?(thanks?|thank you|thx|ok(ay)?|great)( so much| a lot)?[\s!.,]*", re.IGNORECASE)

HELLO = "Hello! What would you like to know about your FinBase account, card, loan, deposit or payment?"
WHAT_I_DO = "I answer questions about FinBase from its six policy documents, and I show where each answer comes from."
WELCOME = "You are welcome. Ask me if you need anything else."
NOT_FOUND = "I could not find this in FinBase's documents, so I won't guess."
UNCONFIRMED = "I found related sections, but I could not confirm an exact answer from them. Please check them below."
UNAVAILABLE = "The answer writer is busy right now. These are the sections that match your question best."


@dataclass
class Reply:
    status: str  # answered, not_offered, not_found, unconfirmed or unavailable
    message: str = ""
    points: list[dict] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)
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
        if GREETING.fullmatch(question):
            return Reply(status="answered", message=HELLO)
        if ABOUT.fullmatch(question):
            return Reply(status="answered", message=WHAT_I_DO)
        if THANKS.fullmatch(question):
            return Reply(status="answered", message=WELCOME)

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
        # An empty answer would look like an open question, and the LLM would rewrite that one.
        turns = [f"Customer: {turn['question']}\nAssistant: {turn['answer'] or '(no answer)'}" for turn in history]
        message = "\n".join([*turns, f"Customer: {question}"])
        return self._ask(prompts.REWRITE, message, prompts.REWRITE_SCHEMA, reply)["question"]

    def _write(self, question: str, hits: list[Hit], reply: Reply) -> None:
        conflicts = self.search.conflicts_between(hits)
        message = self._message(question, hits, conflicts, reply.searched_for)
        # Numbers a point may contain besides the ones in its own sources.
        known = numbers(" ".join([question, reply.searched_for, *(c["note"] for c in conflicts)]))

        draft = self._ask(prompts.ANSWER, message, prompts.ANSWER_SCHEMA, reply)
        problems = find_problems(draft, hits, known)
        if problems:
            again = f"{message}\n\n{prompts.RETRY.format(problems=problems)}"
            draft = self._ask(prompts.ANSWER, again, prompts.ANSWER_SCHEMA, reply)
            problems = find_problems(draft, hits, known)
        text = " ".join(point["text"] for point in draft["points"])
        chosen = [
            conflict
            for number, conflict in enumerate(conflicts, start=1)
            if number in draft["disagreements"] or is_about(text, conflict)
        ]

        if problems:
            reply.status, reply.message = "unconfirmed", UNCONFIRMED
            reply.sources = self._sources(hits[:3])
        elif has_no_answer(draft, hits, chosen, reply.searched_for):
            reply.status, reply.message = "not_found", NOT_FOUND
            reply.sources = self._sources(hits[:3])
        else:
            reply.status = draft["status"]
            points = [
                {"text": point["text"], "sources": exact_sources(point, hits, known)}
                for point in draft["points"]
                if point["sources"]
            ]
            self._attach_sources(points, chosen, hits, reply)

    def _message(self, question: str, hits: list[Hit], conflicts: list[dict], searched_for: str) -> str:
        parts = [
            f"[{number}] {self.search.documents[hit.doc]['name']}, {hit.section}: {hit.title}\n{hit.text}"
            for number, hit in enumerate(hits, start=1)
        ]
        if conflicts:
            listed = [f"{n}. Only about {c['about']}: {c['note']}" for n, c in enumerate(conflicts, start=1)]
            parts.append("Known disagreements:\n" + "\n".join(listed))
        # Gemini sometimes garbles the ₹ sign in its replies, so it only sees "Rs."
        sources = "\n\n".join(parts).replace("₹", "Rs. ")
        meaning = f"\n(In plain English: {searched_for})" if searched_for != question else ""
        message = f"Sources:\n\n{sources}\n\nCustomer's question: {question}{meaning}"
        if language := hindi_or_hinglish(question):  # the English sources pull the LLM towards English
            message += f"\n\nWrite every point in {language}. Translate the sources, do not copy English sentences."
        return message

    def _ask(self, system: str, user: str, schema: dict, reply: Reply) -> dict:
        result = llm.ask(system, user, schema, self.order)
        reply.model = result.model
        reply.tokens_in += result.tokens_in
        reply.tokens_out += result.tokens_out
        reply.llm_calls += 1
        return result.data

    def _attach_sources(self, points: list[dict], conflicts: list[dict], hits: list[Hit], reply: Reply) -> None:
        """Number the sources in the order the answer uses them, with the policy rule before the FAQ."""
        noted = [
            {"text": c["note"], "sources": [n for n, hit in enumerate(hits, start=1) if hit.id in c["chunks"]]}
            for c in conflicts
        ]
        used: list[int] = []
        for point in points + noted:
            for number in sorted(point["sources"], key=lambda n: hits[n - 1].section.startswith("FAQ")):
                if number not in used:
                    used.append(number)
        reply.sources = self._sources([hits[number - 1] for number in used])

        def renumbered(group: list[dict]) -> list[dict]:
            return [
                {"text": rupee_sign(p["text"]), "sources": sorted({used.index(n) + 1 for n in p["sources"]})}
                for p in group
            ]

        reply.points, reply.conflicts = renumbered(points), renumbered(noted)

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


def is_about(answer: str, conflict: dict) -> bool:
    """Show a contradiction also when the LLM did not choose it but wrote about it anyway.
    Otherwise the answer would quietly give only one of the two versions."""
    return "words" in conflict and re.search(conflict["words"], answer, re.IGNORECASE) is not None


def has_no_answer(draft: dict, hits: list[Hit], conflicts: list[dict], question: str) -> bool:
    named = {number for point in draft["points"] for number in point["sources"]}
    if draft["status"] == "not_found" or not (named or conflicts):
        return True
    return not refusal_is_supported(draft, [hits[number - 1] for number in named], question)


def refusal_is_supported(draft: dict, sources: list[Hit], question: str) -> bool:
    """"FinBase does not offer this" is a strong claim, so a source has to say it about the same
    product. The two must share a word that is not a general one, such as "loan"."""
    said = " ".join(point["text"] for point in draft["points"])
    lines = [line for hit in sources for line in hit.text.split("\n")]
    if draft["status"] == "not_offered":
        lines = [line for line in lines if REFUSAL.search(line)]
        said += f" {question}"  # in English, also when the answer is in Hindi
    elif not REFUSAL.search(said):
        return True
    in_answer = set(keywords(said)) - GENERAL_WORDS
    in_sources = set(keywords(" ".join(lines))) - GENERAL_WORDS
    return any(same_word(one, other) for one in in_answer for other in in_sources)


def same_word(one: str, other: str) -> bool:
    """Also true for "crypto" and "cryptocurrency"."""
    short, long = sorted((one, other), key=len)
    return short == long or (len(short) > 3 and long.startswith(short))


def rupee_sign(text: str) -> str:
    return re.sub(r"\bRs\.?\s*(?=\d)", "₹", text)


def exact_sources(point: dict, hits: list[Hit], known: set[str]) -> list[int]:
    """The LLM often names a source too many, such as the section of another card. If some of them
    have every number of the point, only those are kept."""
    # The GST rate is left out, because the sources write it as "18% GST" or only "GST".
    wanted = numbers(re.sub(r"18% GST", "GST", point["text"])) - known
    exact = [n for n in point["sources"] if wanted <= numbers(full_text(hits[n - 1]))]
    return exact or point["sources"]


def full_text(hit: Hit) -> str:
    return f"{hit.section} {hit.title} {hit.text}"


def find_problems(draft: dict, hits: list[Hit], known: set[str]) -> str:
    """Check the draft without an LLM: every point needs a real source, and every number in the
    point must be in one of the sources it names, or already known from the question."""
    if draft["status"] == "not_found" or not any(point["sources"] for point in draft["points"]):
        return ""
    problems = []
    for point in draft["points"]:
        named = [n for n in point["sources"] if 1 <= n <= len(hits)]
        if not named or len(named) != len(point["sources"]):
            problems.append(f'- "{point["text"]}" does not name a source from the list.')
            continue
        text = " ".join(full_text(hits[n - 1]) for n in named)
        unknown = numbers(point["text"]) - numbers(text) - known
        if unknown:
            listed = ", ".join(sorted(unknown))
            problems.append(f'- "{point["text"]}" has numbers that its sources do not have: {listed}.')
    return "\n".join(problems)

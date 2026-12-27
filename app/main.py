"""The web API. Interactive docs are at /docs."""

import json
import logging
import time
from collections import defaultdict, deque
from dataclasses import asdict

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.answer import Assistant
from app.config import INDEX_FOLDER, MODEL_FOLDER, PDF_FOLDER, WEB_FOLDER
from app.search import Search
from app.text import normalise

QUESTIONS_PER_MINUTE = 12  # for one visitor, so that nobody can use up the free LLM quota
CACHE_SIZE = 300

logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("finbase")

app = FastAPI(
    title="FinBase support assistant",
    version="1.0",
    description="Answers customer questions from FinBase's six policy documents, with sources.",
)
assistant = Assistant(Search(INDEX_FOLDER, MODEL_FOLDER))
cache: dict[str, dict] = {}
visits: dict[str, deque] = defaultdict(deque)


class Turn(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=3000)


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=500, examples=["What is the minimum FD deposit?"])
    history: list[Turn] = Field(default=[], max_length=3, description="Earlier turns, oldest first")


class Source(BaseModel):
    number: int
    document: str
    section: str
    title: str
    page: int
    text: str
    note: str = Field(description="A mistake in the PDF at this place that was corrected")
    link: str
    score: float = Field(description="Similarity with the question, from 0 to 1")


class Point(BaseModel):
    text: str
    sources: list[int] = Field(description="Numbers of the sources this point comes from")


class Answer(BaseModel):
    status: str = Field(description="answered, not_offered, not_found, unconfirmed or unavailable")
    message: str
    points: list[Point]
    conflicts: list[Point] = Field(description="Where the documents contradict each other on this question")
    sources: list[Source]
    searched_for: str = Field(description="The question that was searched, after any rewriting")
    model: str
    seconds: float


@app.post("/api/ask")
def ask(body: Question, request: Request) -> Answer:
    check_limit(request)
    question = body.question.strip()
    key = normalise(question) if not body.history else ""

    if key in cache:
        reply = {**cache[key], "seconds": 0.0}
    else:
        reply = asdict(assistant.reply(question, [turn.model_dump() for turn in body.history]))
        if key and reply["status"] != "unavailable":
            if len(cache) >= CACHE_SIZE:
                cache.pop(next(iter(cache)))
            cache[key] = reply

    # The question itself is not logged: people paste card and account numbers into support chats.
    fields = ("status", "model", "llm_calls", "tokens_in", "tokens_out", "seconds")
    line = {name: reply[name] for name in fields}
    line["conflicts"] = len(reply["conflicts"])
    line["sections"] = [source["id"] for source in reply["sources"]]
    line["best_score"] = max((source["score"] for source in reply["sources"]), default=0)
    log.info(json.dumps(line))
    return Answer(**reply)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "documents": len(assistant.search.documents), "chunks": len(assistant.search.chunks)}


@app.get("/api/documents")
def documents() -> list[dict]:
    """The six policy documents the assistant can answer from."""
    return [{**d, "link": f"/pdfs/{d['file']}"} for d in assistant.search.documents.values()]


def check_limit(request: Request) -> None:
    visitor = request.headers.get("x-forwarded-for", request.client.host if request.client else "")
    times = visits[visitor.split(",")[0]]
    now = time.monotonic()
    while times and now - times[0] > 60:
        times.popleft()
    if len(times) >= QUESTIONS_PER_MINUTE:
        raise HTTPException(429, "You are asking very fast. Please wait a minute and try again.")
    times.append(now)


app.mount("/pdfs", StaticFiles(directory=PDF_FOLDER), name="pdfs")
if WEB_FOLDER.exists():
    app.frontend("/", directory=str(WEB_FOLDER))

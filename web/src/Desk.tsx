import { type FormEvent, useEffect, useRef, useState } from "react";
import AnswerCard from "./AnswerCard";
import { askQuestion, loadDocuments, type PolicyDocument, type Turn } from "./api";
import { DocumentList, SourcePage } from "./Ledger";

const EXAMPLES = [
  ["Loans", "What will it cost to close my personal loan after 26 months?"],
  ["Payments", "ATM did not give cash but my account was debited"],
  ["Cards", "Late fee on a credit card bill of ₹7,000?"],
  ["Hinglish", "UPI payment fail ho gaya, paisa kab wapas aayega?"],
  ["Loans", "What is the stamp duty charge on a personal loan?"],
  ["Investing", "Can I buy Bitcoin on FinBase?"],
];

type Selected = { turn: number; source: number };

export default function Desk() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [selected, setSelected] = useState<Selected | null>(null);
  const [documents, setDocuments] = useState<PolicyDocument[]>([]);
  const [sheetOpen, setSheetOpen] = useState(false); // on phones the source opens as a sheet
  const input = useRef<HTMLInputElement>(null);
  const latest = useRef<HTMLDivElement>(null);

  const waiting = turns.some((turn) => !turn.answer && !turn.error);
  const lastId = turns.at(-1)?.id;

  useEffect(() => {
    loadDocuments().then(setDocuments, () => {});
  }, []);

  useEffect(() => {
    latest.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [lastId]);

  async function send(question: string) {
    const earlier = turns.filter((turn) => turn.answer);
    const id = Date.now();
    setTurns([...turns.filter((turn) => !turn.error), { id, question }]);
    setText("");
    const update = (change: Partial<Turn>) =>
      setTurns((now) => now.map((turn) => (turn.id === id ? { ...turn, ...change } : turn)));
    try {
      const answer = await askQuestion(question, earlier);
      update({ answer });
      if (answer.sources.length) setSelected({ turn: id, source: 1 });
    } catch (error) {
      update({ error: (error as Error).message });
    }
    // Not on phones, where the keyboard would open and cover the answer.
    if (window.matchMedia("(pointer: fine)").matches) input.current?.focus({ preventScroll: true });
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    const question = text.trim();
    if (question.length > 1 && !waiting) send(question);
  }

  function startAgain() {
    setTurns([]);
    setSelected(null);
    setSheetOpen(false);
    input.current?.focus();
  }

  const openTurn = turns.find((turn) => turn.id === selected?.turn);
  const source = openTurn?.answer?.sources.find((item) => item.number === selected?.source);

  return (
    <main className="desk">
      <section className="talk" aria-label="Conversation">
        {turns.length === 0 ? (
          <div className="welcome">
            <h1>Ask about your FinBase account, card, loan or payment</h1>
            <p>
              Answers come only from FinBase&rsquo;s six policy documents. Every line shows the section and page it
              was taken from.
            </p>
            <ul className="examples">
              {EXAMPLES.map(([topic, question]) => (
                <li key={question}>
                  <button type="button" onClick={() => send(question)}>
                    <span>{topic}</span>
                    {question}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <div className="turns" aria-live="polite">
            {turns.map((turn) => (
              <div key={turn.id} ref={turn.id === lastId ? latest : undefined} className="turn">
                <AnswerCard
                  turn={turn}
                  openSource={selected?.turn === turn.id ? selected.source : null}
                  onOpenSource={(number) => {
                    setSelected({ turn: turn.id, source: number });
                    setSheetOpen(true);
                  }}
                  onRetry={() => send(turn.question)}
                />
              </div>
            ))}
          </div>
        )}

        <form className="ask" onSubmit={onSubmit}>
          <label htmlFor="question" className="hidden">
            Your question
          </label>
          <input
            id="question"
            ref={input}
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={turns.length ? "Ask a follow-up" : "Type your question"}
            maxLength={500}
            autoComplete="off"
          />
          <button type="submit" disabled={waiting || text.trim().length < 2}>
            Ask
          </button>
          <p>
            This is a demo, not a real bank service. Never type a PIN, OTP or card number.
            {turns.length > 0 && (
              <button type="button" className="link" onClick={startAgain}>
                Start a new chat
              </button>
            )}
          </p>
        </form>
      </section>

      <aside className={sheetOpen ? "ledger open" : "ledger"} aria-label="Source document">
        {source ? (
          <SourcePage
            source={source}
            answer={openTurn!.answer!}
            document={documents.find((item) => item.name === source.document)}
            onClose={() => setSheetOpen(false)}
          />
        ) : (
          <DocumentList documents={documents} />
        )}
      </aside>
    </main>
  );
}

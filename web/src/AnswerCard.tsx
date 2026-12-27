import type { Answer, Turn } from "./api";

type Props = {
  turn: Turn;
  openSource: number | null;
  onOpenSource: (number: number) => void;
  onRetry: () => void;
};

export default function AnswerCard({ turn, openSource, onOpenSource, onRetry }: Props) {
  const { question, answer, error } = turn;
  return (
    <article>
      <h2>{question}</h2>
      {!answer && !error && <p className="reading">Reading the documents</p>}
      {error && (
        <p className="error">
          {error}{" "}
          <button type="button" className="link" onClick={onRetry}>
            Try again
          </button>
        </p>
      )}
      {answer && <AnswerBody question={question} answer={answer} openSource={openSource} onOpenSource={onOpenSource} />}
    </article>
  );
}

type BodyProps = { question: string; answer: Answer } & Pick<Props, "openSource" | "onOpenSource">;

function AnswerBody({ question, answer, openSource, onOpenSource }: BodyProps) {
  const label = labelFor(answer);
  return (
    <>
      {label && <p className={`stamp ${label.tone}`}>{label.text}</p>}
      {answer.message && <p>{answer.message}</p>}

      {answer.points.map((point) => (
        <p key={point.text}>
          {point.text}{" "}
          <span className="refs">
            {point.sources.map((number) => (
              <button
                key={number}
                type="button"
                aria-pressed={openSource === number}
                aria-label={`Show source ${number}`}
                onClick={() => onOpenSource(number)}
              >
                {number}
              </button>
            ))}
          </span>
        </p>
      ))}

      {answer.sources.length > 0 && (
        <div className="sources">
          <h3>{answer.points.length ? "Sources" : "Closest sections"}</h3>
          <ol>
            {answer.sources.map((source) => (
              <li key={source.number}>
                <button type="button" aria-pressed={openSource === source.number} onClick={() => onOpenSource(source.number)}>
                  <span className="number">{source.number}</span>
                  <span className="where">
                    {source.document}, {source.section}
                    <small>{source.title}</small>
                  </span>
                  <span className="page">page {source.page}</span>
                </button>
              </li>
            ))}
          </ol>
        </div>
      )}
      <p className="meta">{details(question, answer)}</p>
    </>
  );
}

function labelFor(answer: Answer) {
  if (answer.differs) return { text: "The documents do not agree", tone: "amber" };
  switch (answer.status) {
    case "not_offered":
      return { text: "Not offered by FinBase", tone: "red" };
    case "not_found":
      return { text: "Not in the documents", tone: "grey" };
    case "unconfirmed":
      return { text: "Not confirmed", tone: "grey" };
    default:
      return null;
  }
}

function details(question: string, answer: Answer) {
  const parts = [];
  if (answer.model) {
    const model = answer.model.split("/").pop();
    parts.push(answer.seconds ? `${model}, ${answer.seconds} s` : `${model}, saved answer`);
  }
  if (answer.searched_for !== question) parts.push(`Searched for: ${answer.searched_for}`);
  return parts.join(" · ");
}

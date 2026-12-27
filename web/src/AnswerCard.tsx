import type { Answer, Point, Turn } from "./api";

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
        <PointLine key={point.text} point={point} openSource={openSource} onOpenSource={onOpenSource} />
      ))}

      {answer.conflicts.length > 0 && <p className="stamp amber">The documents do not agree</p>}
      {answer.conflicts.map((conflict) => (
        <PointLine key={conflict.text} point={conflict} openSource={openSource} onOpenSource={onOpenSource} />
      ))}

      {answer.sources.length > 0 && (
        <div className="sources">
          <h3>{answer.points.length + answer.conflicts.length ? "Sources" : "Closest sections"}</h3>
          <ol>
            {answer.sources.map((source) => (
              <li key={source.number}>
                <button type="button" aria-pressed={openSource === source.number} onClick={() => onOpenSource(source.number)}>
                  <span className="number">{source.number}</span>
                  <span className="where">
                    {source.document}, {source.section}
                    <small>{source.title}</small>
                  </span>
                  <span className="page" title="Match: similarity with the question, from 0 to 1">
                    page {source.page}
                    <small>match {source.score.toFixed(2)}</small>
                  </span>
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

type PointProps = { point: Point } & Pick<Props, "openSource" | "onOpenSource">;

function PointLine({ point, openSource, onOpenSource }: PointProps) {
  return (
    <p>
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
  );
}

function labelFor(answer: Answer) {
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
  if (answer.searched_for && answer.searched_for !== question) parts.push(`Searched for: ${answer.searched_for}`);
  return parts.join(" · ");
}

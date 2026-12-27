import { type ReactNode, useEffect, useRef } from "react";
import type { Answer, PolicyDocument, Source } from "./api";

const NUMBER = /(₹?\d[\d,]*(?:\.\d+)?%?)/g;

type Props = { source: Source; answer: Answer; document?: PolicyDocument; onClose: () => void };

/** One section of a policy, with the numbers that the answer took from it highlighted. */
export function SourcePage({ source, answer, document, onClose }: Props) {
  const quoted = [...answer.points, ...answer.conflicts]
    .filter((point) => point.sources.includes(source.number))
    .flatMap((point) => point.text.match(NUMBER) ?? []);
  const used = new Set(quoted.map(plain));
  const mark = (text: string) => highlight(text, used);
  const paper = useRef<HTMLDivElement>(null);

  // In a long fee table the row that matters can be far down, so scroll to the first highlight.
  useEffect(() => {
    const panel = paper.current!.parentElement!;
    const first = paper.current!.querySelector("mark");
    const distance = first ? first.getBoundingClientRect().top - panel.getBoundingClientRect().top : 0;
    panel.scrollTop = first ? panel.scrollTop + distance - panel.clientHeight / 2 : 0;
  }, [source, answer]);

  return (
    <div className="paper" ref={paper}>
      <div className="paper-top">
        <p>
          {source.document}
          {document && <span>{document.code}</span>}
        </p>
        <button type="button" className="close" onClick={onClose}>
          Close
        </button>
      </div>
      <h2>
        <span>{source.section}</span>
        {source.title}
      </h2>
      <div className="lines">
        {source.text.split("\n").map((line, index) =>
          line.includes(" | ") ? <Row key={index} line={line} mark={mark} /> : <Line key={index} line={line} mark={mark} />,
        )}
      </div>
      {source.note && <p className="note">{source.note}</p>}
      <a href={source.link} target="_blank" rel="noreferrer">
        Open page {source.page} of the PDF
      </a>
    </div>
  );
}

type Mark = (text: string) => ReactNode;

function Line({ line, mark }: { line: string; mark: Mark }) {
  const bullet = line.startsWith("• ");
  const text = bullet ? line.slice(2) : line;
  const label = text.match(/^[^:.]{3,60}:(?= |$)/)?.[0] ?? "";
  return (
    <p className={bullet ? "bullet" : undefined}>
      {label && <strong>{mark(label)}</strong>}
      {mark(text.slice(label.length))}
    </p>
  );
}

/** A table row, stored as "Late fee | FinBase Neo: ₹400 | FinBase Luxe: ₹400". */
function Row({ line, mark }: { line: string; mark: Mark }) {
  const [name, ...cells] = line.split(" | ");
  return (
    <div className="row">
      <strong>{mark(name)}</strong>
      <dl>
        {cells.map((cell) => {
          const split = cell.indexOf(": ");
          return (
            <div key={cell}>
              <dt>{cell.slice(0, split)}</dt>
              <dd>{mark(cell.slice(split + 2))}</dd>
            </div>
          );
        })}
      </dl>
    </div>
  );
}

export function DocumentList({ documents }: { documents: PolicyDocument[] }) {
  return (
    <div className="paper">
      <h2>The six documents this desk reads</h2>
      {documents.length === 0 && <p>The server is waking up. This can take a few seconds.</p>}
      <ul className="documents">
        {documents.map((document) => (
          <li key={document.id}>
            <a href={document.link} target="_blank" rel="noreferrer">
              {document.name}
            </a>
            <span>
              {document.code}, from {document.effective}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function plain(number: string) {
  return number.replace(/[₹,%]/g, "").replace(/\.0+$|(\.\d*?)0+$/, "$1");
}

function highlight(text: string, used: Set<string>): ReactNode {
  return text.split(NUMBER).map((part, index) => (index % 2 && used.has(plain(part)) ? <mark key={index}>{part}</mark> : part));
}

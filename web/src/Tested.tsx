import { useState } from "react";
import issues from "../../data/known_issues.json";
import results from "../../evaluation/results/summary.json";

type Share = { yes: number; of: number };
type Outcome = { correct: boolean; answer: string[]; conflicts: string[]; sources: string[] };
type Item = {
  id: string;
  type: string;
  set: string;
  question: string;
  earlier: string[];
  app: Outcome | null;
  plain: Outcome | null;
};

const items = results.questions as Item[];
const keptAside = items.filter((item) => item.set === "final").length;
const plain = results.systems.plain.final;
const app = results.systems.gemini.final;
const backup = results.systems["gemini-backup"].final;

const MEASURES: [string, Share, Share][] = [
  ["Correct answers", plain.correct, app.correct],
  ["Correct when the PDFs have the answer", plain.answered, app.answered],
  ["Said “not in the documents” when it is not there", plain.refused, app.refused],
  ["Shows the section that has the answer", plain.right_section, app.right_section],
  ["Fully supported by the cited text, judged by another LLM", plain.supported, app.supported],
];

const FILTERS: [string, (item: Item) => boolean][] = [
  ["All", () => true],
  ["Kept aside", (item) => item.set === "final"],
  ["This app was wrong", (item) => item.app?.correct === false],
  ["Plain setup was wrong", (item) => item.plain?.correct === false],
  ["Not in the documents", (item) => item.type === "not in the documents"],
  ["Documents disagree", (item) => item.type === "documents differ"],
];

const share = ({ yes, of }: Share) => `${yes} of ${of}`;
const percent = (value: number) => `${Math.round(value * 100)}%`;

export default function Tested() {
  const [filter, setFilter] = useState(0);
  const shown = items.filter(FILTERS[filter][1]);

  return (
    <main className="tested">
      <h1>How it was tested</h1>
      <p>
        There are {items.length} test questions, and the right answer to each one was looked up in the PDFs.{" "}
        {items.length - keptAside} of them were used while building. The other {keptAside} were kept aside and asked
        only once, after everything was finished. A mistake found in that last run was fixed later, but the score was
        left as it was.
      </p>

      <h2>Answers to the {keptAside} questions kept aside</h2>
      <p>
        The plain setup is the simplest form of RAG: raw PDF text cut every 700 characters, the four closest pieces,
        and the same LLM. Both setups give the LLM about the same amount of text from the PDFs.
      </p>
      <table>
        <thead>
          <tr>
            <th />
            <th>Plain setup</th>
            <th>This app</th>
          </tr>
        </thead>
        <tbody>
          {MEASURES.map(([label, before, after], index) => (
            <tr key={label} className={index === 0 ? "main" : undefined}>
              <th>{label}</th>
              <td>{share(before)}</td>
              <td>{share(after)}</td>
            </tr>
          ))}
          <tr>
            <th>Time for one answer, median</th>
            <td>{plain.median_seconds} s</td>
            <td>{app.median_seconds} s</td>
          </tr>
        </tbody>
      </table>

      <p>
        If the main model is busy or out of free quota, a backup model writes the answers. It was tested later with the
        same questions and got {share(backup.correct)} right.
      </p>

      <h2>Search</h2>
      <p>
        Measured without an LLM. “Found” is how often the needed facts are in the top five results. “Rank” is 1 when a
        right section comes first, 0.5 when it comes second, and so on.
      </p>
      <table>
        <thead>
          <tr>
            <th />
            <th>Found</th>
            <th>Rank</th>
          </tr>
        </thead>
        <tbody>
          {results.search.map((row) => (
            <tr key={row.name} className={row.name.includes("(live)") ? "main" : undefined}>
              <th>{row.name}</th>
              <td>{percent(row.all.found)}</td>
              <td>{row.all.mrr.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Where the PDFs contradict themselves</h2>
      <p>When a question is about one of these, the app shows both versions and does not pick one.</p>
      <ul className="issues">
        {issues.contradictions.map((issue) => (
          <li key={issue.note}>
            <strong>{issue.document}.</strong> {issue.note}
          </li>
        ))}
      </ul>

      <h2>Every question</h2>
      <div className="filters">
        {FILTERS.map(([label, test], index) => (
          <button key={label} type="button" aria-pressed={filter === index} onClick={() => setFilter(index)}>
            {label} ({items.filter(test).length})
          </button>
        ))}
      </div>
      <ul className="questions">
        {shown.map((item) => (
          <li key={item.id}>
            <details>
              <summary>
                <span>
                  {item.earlier.length > 0 && <small>After “{item.earlier.join("”, “")}”</small>}
                  {item.question}
                </span>
                <Mark name="App" outcome={item.app} />
                <Mark name="Plain" outcome={item.plain} />
              </summary>
              <Result name="This app" outcome={item.app} />
              <Result name="Plain setup" outcome={item.plain} />
            </details>
          </li>
        ))}
      </ul>
    </main>
  );
}

function Mark({ name, outcome }: { name: string; outcome: Outcome | null }) {
  if (!outcome) return <span />;
  return <span className={outcome.correct ? "right" : "wrong"}>{`${name} ${outcome.correct ? "right" : "wrong"}`}</span>;
}

function Result({ name, outcome }: { name: string; outcome: Outcome | null }) {
  if (!outcome) return null;
  const lines = [...outcome.answer, ...outcome.conflicts];
  return (
    <div>
      <h3>{name}</h3>
      {lines.length === 0 && <p>Not in the documents.</p>}
      {lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
      {lines.length > 0 && <p className="from">{[...new Set(outcome.sources)].join(" · ")}</p>}
    </div>
  );
}

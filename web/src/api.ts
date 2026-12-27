export type Status = "answered" | "not_offered" | "not_found" | "unconfirmed" | "unavailable";

export type Source = {
  number: number;
  document: string;
  section: string;
  title: string;
  page: number;
  text: string;
  note: string;
  link: string;
  score: number;
};

export type Point = { text: string; sources: number[] };

export type Answer = {
  status: Status;
  message: string;
  points: Point[];
  conflicts: Point[];
  sources: Source[];
  searched_for: string;
  model: string;
  seconds: number;
};

export type PolicyDocument = { id: string; name: string; code: string; effective: string; link: string };

export type Turn = { id: number; question: string; answer?: Answer; error?: string };

export async function askQuestion(question: string, earlier: Turn[]): Promise<Answer> {
  const history = earlier
    .filter((turn) => turn.answer?.sources.length)
    .slice(-3)
    .map(({ question, answer }) => ({
      question,
      answer: [...answer!.points, ...answer!.conflicts].map((point) => point.text).join(" ") || answer!.message,
    }));

  let response: Response;
  try {
    response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, history }),
    });
  } catch {
    throw new Error("Could not reach the help desk. Check your internet and try again.");
  }
  if (response.status === 429) throw new Error((await response.json()).detail);
  if (!response.ok) throw new Error("Something went wrong on our side. Please try again.");
  return response.json();
}

export async function loadDocuments(): Promise<PolicyDocument[]> {
  const response = await fetch("/api/documents");
  return response.ok ? response.json() : [];
}

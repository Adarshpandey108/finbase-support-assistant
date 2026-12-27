import { lazy, Suspense, useEffect, useState } from "react";
import Desk from "./Desk";

const Tested = lazy(() => import("./Tested")); // holds all test results, so it is loaded only when opened

const currentPage = () => (window.location.hash === "#tested" ? "tested" : "ask");

export default function App() {
  const [page, setPage] = useState(currentPage);

  useEffect(() => {
    const onChange = () => {
      setPage(currentPage());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  return (
    <>
      <header className="top">
        <a className="brand" href="#ask">
          FinBase <span>help desk</span>
        </a>
        <nav aria-label="Main">
          <a href="#ask" aria-current={page === "ask" ? "page" : undefined}>
            Ask
          </a>
          <a href="#tested" aria-current={page === "tested" ? "page" : undefined}>
            How it was tested
          </a>
          <a href="/docs">API</a>
        </nav>
      </header>
      {/* The desk stays mounted so that the conversation is still there when you come back. */}
      <div hidden={page !== "ask"}>
        <Desk />
      </div>
      <Suspense>{page === "tested" && <Tested />}</Suspense>
    </>
  );
}

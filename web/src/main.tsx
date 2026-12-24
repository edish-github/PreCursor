import { Component, type ReactNode, StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { Link, Route, Switch, useLocation } from "wouter";
import { Ask } from "./pages/Ask";
import { CasePage } from "./pages/Case";
import { CasesPage } from "./pages/Cases";
import { SharedFile } from "./pages/File";
import { Proof } from "./pages/Proof";
import { Reader } from "./pages/Reader";
import { Replay } from "./pages/Replay";
import "./styles.css";
import { Bar } from "./ui";

const Lost = () => (
  <div className="page">
    <Bar />
    <main id="main" className="notice">
      <h1 className="mid">There is nothing at this address.</h1>
      <Link href="/" className="btn">
        Ask a question
      </Link>
    </main>
  </div>
);

/** If a screen fails, say so and offer a way on. Cases are already saved by then. */
class Safe extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="page">
        <main id="main" className="notice">
          <h1 className="mid">Something went wrong on this page.</h1>
          <p className="soft">It is our mistake. Your cases are still saved in this browser.</p>
          <button type="button" className="btn" onClick={() => location.reload()}>
            Load the page again
          </button>
          <a href="/cases">Your cases</a>
        </main>
      </div>
    );
  }
}

function App() {
  const [at] = useLocation();
  // A new page starts at the top, and a screen reader starts at its heading.
  useEffect(() => {
    scrollTo(0, 0);
    const heading = document.querySelector<HTMLElement>("h1");
    if (heading && document.activeElement === document.body) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
  }, [at]);
  return (
    <>
      <a className="btn skip" href="#main">
        Skip to the content
      </a>
      <Safe key={at}>
        <Switch>
          <Route path="/" component={Ask} />
          <Route path="/cases" component={CasesPage} />
          <Route path="/case/:id/:step">{({ id, step }) => <CasePage key={id} id={id} step={step} />}</Route>
          <Route path="/file" component={SharedFile} />
          <Route path="/proof" component={Proof} />
          <Route path="/proof/replay" component={Replay} />
          <Route path="/proof/reader" component={Reader} />
          <Route component={Lost} />
        </Switch>
      </Safe>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

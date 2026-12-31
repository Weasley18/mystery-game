import { useEffect, useRef } from "react";
import PagedReader from "../PagedReader.jsx";

const words = (value) => (value || "—").replace(/_/g, " ");

export default function VerdictSheet({ verdict, nextScenario, onNext, onBack }) {
  const dialog = useRef(null);
  useEffect(() => {
    if (dialog.current.open) return;
    dialog.current.showModal();
    dialog.current.querySelector("h2").focus({ preventScroll: true });
  }, []);
  return (
    <dialog className="verdict-sheet" ref={dialog} aria-labelledby="verdict-title" onCancel={(event) => event.preventDefault()}>
      <PagedReader title="Verdict" headingId="verdict-title" revision={verdict.solution}>
        <p className={`mega ${verdict.correct ? "yes" : "no"}`}>{verdict.yes_or_no || (verdict.correct ? "Yes" : "No")}</p>
        <p className="sub">{verdict.correct ? "The jury matched the sealed truth" : "The jury missed the sealed truth"}</p>
        <div className="verdict-facts">
          <div className="fact">
            <span className="lbl">Jury majority</span>
            <strong>{verdict.majority ? words(verdict.majority) : "hung jury"}</strong>
          </div>
          <div className="fact">
            <span className="lbl">Sealed truth</span>
            <strong>{words(verdict.verdict_truth)}</strong>
          </div>
          {verdict.correct && (
            <div className="fact unlock">
              <span className="lbl">Progress</span>
              <strong>Level {verdict.level || "?"} cleared{nextScenario ? ` · Level ${nextScenario.level} unlocked` : ""}</strong>
            </div>
          )}
        </div>
        <section className="reason">
          <h3>What really happened</h3>
          <p>{verdict.solution}</p>
        </section>
      </PagedReader>
      <div className="verdict-actions">
        {nextScenario && <button className="primary" onClick={onNext}>Open level {verdict.next_level}</button>}
        <button className="secondary" onClick={onBack}>Back to cases</button>
      </div>
    </dialog>
  );
}

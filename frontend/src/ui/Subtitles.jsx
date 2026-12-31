import { useEffect, useRef } from "react";
import { onWord } from "../voice/index.js";
import { useStage } from "../stage/store.js";

const TITLES = { prosecution: "Prosecution", defense: "Defense", judge: "The Bench" };

/** The line being spoken. Words light up as they are said. */
export default function Subtitles({ names, asked, waiting }) {
  const line = useStage((s) => s.line);
  const said = useRef(null);
  const rest = useRef(null);

  useEffect(() => {
    if (!line) return undefined;
    const show = (count) => {
      if (!said.current) return;
      said.current.textContent = line.text.slice(0, count);
      rest.current.textContent = line.text.slice(count);
    };
    show(0);
    return onWord(show);
  }, [line]);

  if (!line) {
    if (!waiting) return <div className="subtitles" aria-hidden="true" />;
    return (
      <div className="subtitles" role="status">
        <p className="speaker"><strong>{names[waiting] || TITLES[waiting]}</strong><span className="dots" aria-hidden="true"><i /><i /><i /></span></p>
        {asked ? <p className="asked">“{asked}”</p> : <p className="asked">rises to speak</p>}
      </div>
    );
  }
  return (
    <div className={`subtitles ${line.role}`}>
      <p className="speaker">
        <strong>{names[line.role] || TITLES[line.role]}</strong>
        <span className="mood-chip">{line.emotion}</span>
      </p>
      {/* Screen readers get the whole sentence once, not every word change. */}
      <p className="sr-only" aria-live="polite">{line.text}</p>
      <p className="line" aria-hidden="true"><span ref={said} /><span ref={rest} className="unsaid">{line.text}</span></p>
    </div>
  );
}

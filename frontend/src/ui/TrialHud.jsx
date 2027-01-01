import { BookOpen, MessagesSquare, Paperclip, Play, RotateCcw, SkipForward, Vote, Volume2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import PagedReader from "../PagedReader.jsx";
import Composer from "./Composer.jsx";
import Subtitles from "./Subtitles.jsx";
import { stage, useStage } from "../stage/store.js";
import { perform, speech } from "../voice/index.js";

const VIEWS = [
  { id: "record", label: "Record", Icon: BookOpen },
  { id: "exhibits", label: "Exhibits", Icon: Paperclip },
  { id: "chat", label: "Jury", Icon: MessagesSquare },
];
const letter = (i) => String.fromCharCode(65 + i);

export default function TrialHud({
  lobby, connection, error, setError, status, debateRound, messages, evidence, agentId, setAgentId, hears,
  authToken, onAsk, onSend, onNext, asked, teamChat, chatDraft, setChatDraft, onSendChat, questionsAsked,
  maxQuestions, votes, voted, playerName,
}) {
  const [view, setView] = useState(null);
  const [seen, setSeen] = useState({ exhibits: 0, chat: 0 });
  const speaking = useStage((s) => s.speaking);
  const thinking = useStage((s) => s.thinking);
  const inspecting = useStage((s) => s.inspecting);
  const connected = connection === "connected";
  const speeches = lobby?.debate_speeches ?? 6;
  const names = useMemo(
    () => ({
      prosecution: lobby?.prosecution?.name || "Prosecution",
      defense: lobby?.defense?.name || "Defense",
      judge: "The Bench",
    }),
    [lobby],
  );
  const statements = messages.filter((m) => m.role !== "system");
  const left = Math.max(0, maxQuestions - questionsAsked);
  const opening = status === "lobby" || status === "debating";
  const fresh = {
    exhibits: Math.max(0, evidence.length - seen.exhibits),
    chat: Math.max(0, teamChat.length - seen.chat),
  };

  function show(id) {
    setView((current) => (current === id ? null : id));
    setSeen({ exhibits: evidence.length, chat: teamChat.length });
  }

  // Space moves the trial on, unless the juror is using a control.
  useEffect(() => {
    if (!opening || !connected) return undefined;
    const press = (event) => {
      if (event.code !== "Space" || event.repeat || event.target.closest?.("input, button, select, textarea, dialog, a")) return;
      event.preventDefault();
      onNext();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [opening, connected, onNext]);

  const held = inspecting && evidence.find((item) => item.id === inspecting);

  return (
    <main className={`trial ${view ? "with-drawer" : ""}`}>
      <h1 className="sr-only">Courtroom</h1>

      <nav className="trial-tabs" aria-label="Jury materials">
        {VIEWS.map(({ id, label, Icon }) => (
          <button type="button" key={id} aria-pressed={view === id} aria-label={label} title={label} onClick={() => show(id)}>
            <Icon aria-hidden="true" /><span>{label}</span>
            {view !== id && fresh[id] > 0 && <b className="badge">{fresh[id]}</b>}
          </button>
        ))}
      </nav>

      {view && (
        <aside className="drawer" aria-label={VIEWS.find((v) => v.id === view).label}>
          <button type="button" className="ghost close" aria-label="Close" onClick={() => setView(null)}><X aria-hidden="true" /></button>
          {view === "record" && (
            <PagedReader title="Record" revision={statements.at(-1)?.id}>
              {!statements.length && <p className="muted">Arguments and answers will appear here.</p>}
              {statements.slice().reverse().map((m) => (
                <article key={m.id} className={`slip ${m.role} ${m.agentId || ""}`}>
                  <h3 className="who">
                    {m.role === "you" ? `${m.name || playerName} asked` : names[m.agentId] || "Counsel"}
                    {m.segments?.length > 0 && (
                      <button type="button" className="replay" aria-label="Hear this again" title="Hear this again"
                        onClick={() => { speech.unlock(); perform(m.agentId, m.segments); }}>
                        <Volume2 aria-hidden="true" />
                      </button>
                    )}
                  </h3>
                  <p>{m.text || "…"}</p>
                </article>
              ))}
            </PagedReader>
          )}
          {view === "exhibits" && (
            <PagedReader title="Exhibits" revision={evidence.length}>
              {!evidence.length && <p className="muted">Nothing entered yet. Good questions bring evidence out.</p>}
              {evidence.map((item, i) => (
                <article className="slip exhibit" key={item.id}>
                  <h3 className="who">Exhibit {letter(i)}</h3>
                  <p>{item.text}</p>
                  <button type="button" className="secondary" onClick={() => { stage.get().inspect?.(item.id); setView(null); }}>Examine</button>
                </article>
              ))}
            </PagedReader>
          )}
          {view === "chat" && (
            <>
              <PagedReader title="Jury chat" revision={teamChat.at(-1)?.id}>
                {!teamChat.length && <p className="muted">Only jurors can read this.</p>}
                {teamChat.slice().reverse().map((m) => (
                  <article key={m.id} className="chat-line"><strong className="who">{m.player_name || "Juror"}</strong><p>{m.text}</p></article>
                ))}
              </PagedReader>
              <form className="inline-form" onSubmit={(event) => { event.preventDefault(); onSendChat(); }}>
                <input aria-label="Message the jury" value={chatDraft} onChange={(event) => setChatDraft(event.target.value)} placeholder="Message the jury…" maxLength={280} />
                <button type="submit" className="secondary" disabled={!connected || !chatDraft.trim()}>Send</button>
              </form>
            </>
          )}
        </aside>
      )}

      <section className="stage-foot">
        {held ? (
          <div className="exhibit-card">
            <div>
              <h2>Exhibit {letter(evidence.indexOf(held))}</h2>
              <p>{held.text}</p>
              <p className="hint">Drag to turn it over.</p>
            </div>
            <button type="button" className="secondary" onClick={() => stage.get().inspect?.(null)}><RotateCcw aria-hidden="true" />Put it back</button>
          </div>
        ) : (
          <Subtitles names={names} asked={asked} waiting={thinking} />
        )}

        <div className="actions" aria-label="Court actions">
          {!connected && (
            <p className="banner" role="status">
              {connection === "lost" ? "The connection closed. Reload the page to rejoin." : connection === "retrying" ? "Reconnecting to the courtroom…" : "Entering the courtroom…"}
            </p>
          )}
          {error && (
            <p className="banner error" role="alert">
              {error}
              <button type="button" className="ghost" aria-label="Dismiss" onClick={() => setError(null)}><X aria-hidden="true" /></button>
            </p>
          )}

          {opening && (
            <div className="action-row">
              <div className="progress" role="img" aria-label={`${debateRound} of ${speeches} arguments heard`}>
                {Array.from({ length: speeches }, (_, i) => (
                  <i key={i} className={`${i % 2 ? "defense" : "prosecution"} ${i < debateRound ? "done" : ""}`} />
                ))}
              </div>
              <button className="primary big" disabled={!connected || Boolean(thinking)} onClick={onNext}>
                {speaking && speaking !== "judge" ? <SkipForward aria-hidden="true" /> : <Play aria-hidden="true" />}
                {debateRound === 0 ? "Hear the first argument" : "Next argument"}
              </button>
            </div>
          )}

          {status === "questioning" && (
            <div className="questioning">
              <Composer
                agentId={agentId}
                setAgentId={setAgentId}
                names={names}
                left={left}
                connected={connected}
                hears={hears}
                authToken={authToken}
                onAsk={onAsk}
                onProblem={setError}
              />
              <div className="verdict-call">
                <p className="hint">{left} {left === 1 ? "question" : "questions"} left</p>
                <button className="secondary" disabled={!connected} onClick={() => onSend({ type: "call_vote" })}>
                  <Vote aria-hidden="true" />Call the vote
                </button>
              </div>
            </div>
          )}

          {status === "voting" && (
            <div className="ballot">
              <h2>{voted ? "Your vote is in" : "How do you find the accused?"}</h2>
              {votes && <p className="hint" role="status">{votes}</p>}
              <div className="ballot-buttons">
                <button className="guilty" aria-pressed={voted === "guilty"} disabled={!connected} onClick={() => onSend({ type: "cast_vote", vote: "guilty" })}>Guilty</button>
                <button className="innocent" aria-pressed={voted === "not_guilty"} disabled={!connected} onClick={() => onSend({ type: "cast_vote", vote: "not_guilty" })}>Not guilty</button>
              </div>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}

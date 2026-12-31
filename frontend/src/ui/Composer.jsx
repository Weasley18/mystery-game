import { Mic, Send, Square, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { API_HTTP } from "../lib/api.js";
import { formatWarning, readHttpWarning } from "../lib/warnings.js";
import { canDictate, canRecord, dictate, record } from "../voice/microphone.js";
import { speech } from "../voice/index.js";

const UNDO_SECONDS = 1.8;

/** Ask by voice or by typing. A spoken question is sent on its own after a moment to undo. */
export default function Composer({ agentId, setAgentId, names, left, connected, hears, authToken, onAsk, onProblem }) {
  const [text, setText] = useState("");
  const [tone, setTone] = useState(null);
  const [mic, setMic] = useState("idle"); // idle | listening | reading | sending
  const signal = useRef(null);
  const ring = useRef(null);
  const input = useRef(null);
  const canSpeak = hears ? canRecord() : canDictate();
  const usable = connected && left > 0;

  const ask = useCallback(
    (question, heardTone) => {
      if (!onAsk({ text: question, tone: heardTone })) return;
      setText("");
      setTone(null);
    },
    [onAsk],
  );

  // The undo window after a spoken question.
  useEffect(() => {
    if (mic !== "sending") return undefined;
    const timer = setTimeout(() => {
      setMic("idle");
      ask(text, tone);
    }, UNDO_SECONDS * 1000);
    return () => clearTimeout(timer);
  }, [mic, text, tone, ask]);

  useEffect(() => () => signal.current && (signal.current.cancelled = true), []);

  async function listen() {
    if (mic === "listening") {
      signal.current.stopped = true;
      return;
    }
    if (mic !== "idle") return;
    speech.unlock();
    speech.stop(); // counsel yields when a juror speaks
    onProblem(null);
    const mine = { stopped: false, cancelled: false };
    signal.current = mine;
    setMic("listening");
    setText("");
    setTone(null);
    try {
      let heard;
      if (hears) {
        const wav = await record({
          signal: mine,
          onLevel: (level) => ring.current?.style.setProperty("--level", level.toFixed(3)),
        });
        if (mine.cancelled) return;
        if (!wav) {
          setMic("idle");
          onProblem(formatWarning("nothing_heard"));
          return;
        }
        setMic("reading");
        const res = await fetch(`${API_HTTP}/voice/hear`, {
          method: "POST",
          headers: { "Content-Type": "audio/wav", Authorization: `Bearer ${authToken}` },
          body: wav,
        });
        if (!res.ok) throw new Error(await readHttpWarning(res));
        heard = await res.json();
      } else {
        heard = { text: await dictate({ signal: mine, onPartial: setText }), tone: null };
      }
      if (mine.cancelled) return;
      if (!heard.text) {
        setMic("idle");
        onProblem(formatWarning("nothing_heard"));
        return;
      }
      setText(heard.text.slice(0, 500));
      setTone(heard.tone);
      setMic("sending");
    } catch (error) {
      if (mine.cancelled) return;
      setMic("idle");
      const blocked = /denied|not-allowed|NotAllowed|Permission/i.test(`${error.name} ${error.message}`);
      onProblem(
        blocked
          ? "The microphone is blocked. Allow it in your browser's address bar, or type your question."
          : formatWarning(error.message || error),
      );
    }
  }

  function edit(value) {
    if (mic === "sending") setMic("idle");
    setText(value);
  }

  const status = {
    listening: "Listening. Stop talking and it sends itself.",
    reading: "Reading your voice…",
    sending: tone && tone !== "calm" ? `You sound ${tone}. Asking…` : "Asking…",
  }[mic];

  return (
    <form
      className={`composer ${mic}`}
      onSubmit={(event) => {
        event.preventDefault();
        setMic("idle");
        if (text.trim() && usable) ask(text.trim(), tone);
      }}
    >
      <div className="who-toggle" role="group" aria-label="Who to ask">
        {["prosecution", "defense"].map((role) => (
          <button key={role} type="button" className={role} aria-pressed={agentId === role} onClick={() => setAgentId(role)}>
            <span>{role === "prosecution" ? "Prosecution" : "Defense"}</span>
            <strong>{names[role]}</strong>
          </button>
        ))}
      </div>
      <div className="ask-row">
        {canSpeak && (
          <button
            type="button"
            ref={ring}
            className="mic"
            disabled={!usable || mic === "reading" || mic === "sending"}
            aria-label={mic === "listening" ? "Stop and send" : "Ask out loud"}
            title={mic === "listening" ? "Stop and send" : "Ask out loud"}
            onClick={listen}
          >
            {mic === "listening" ? <Square aria-hidden="true" /> : <Mic aria-hidden="true" />}
          </button>
        )}
        <div className="ask-field">
          <input
            ref={input}
            aria-label="Your question"
            value={text}
            onChange={(event) => edit(event.target.value)}
            placeholder={left ? (canSpeak ? "Speak, or type a question…" : "Type a question…") : "No questions left"}
            maxLength={500}
            disabled={!left || mic === "listening" || mic === "reading"}
          />
          {mic === "sending" && <span className="undo-bar" style={{ animationDuration: `${UNDO_SECONDS}s` }} />}
        </div>
        {mic === "sending" ? (
          <button type="button" className="secondary" onClick={() => { setMic("idle"); input.current?.focus(); }}>
            <X aria-hidden="true" />Wait
          </button>
        ) : (
          <button className="primary" disabled={!usable || !text.trim() || mic !== "idle"}>
            <Send aria-hidden="true" />Ask
          </button>
        )}
      </div>
      <p className="composer-status" role="status">{status}</p>
    </form>
  );
}

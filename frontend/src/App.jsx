import { Scale, SlidersHorizontal, Volume2, VolumeX } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import "./App.css";
import QuickOptions from "./QuickOptions.jsx";
import { AuthPanel, BriefPanel, CasesPanel } from "./ui/panels.jsx";
import TrialHud from "./ui/TrialHud.jsx";
import VerdictSheet from "./ui/VerdictSheet.jsx";
import { API_HTTP, API_WS } from "./lib/api.js";
import { formatWarning, readHttpWarning } from "./lib/warnings.js";
import { cue, reducedMotion, stage, useStage } from "./stage/store.js";
import { addSegment, ambience, loadMuted, perform, setMuted, speech } from "./voice/index.js";

const Stage = lazy(() => import("./stage/Stage.jsx"));

const STORAGE_KEY = "courtroom_session";
const AUTH_KEY = "courtroom_auth";
const MAX_QUESTIONS = 7;
const RETRY_DELAYS = [600, 1500, 3000, 5000, 8000, 12000];

const read = (store, key) => {
  try {
    return JSON.parse(store.getItem(key) || "null");
  } catch {
    return null;
  }
};
const toAuth = (data) => ({
  token: data.token,
  userId: data.user_id,
  username: data.username,
  clearedLevels: data.cleared_levels,
  maxUnlockedLevel: data.max_unlocked_level,
});
const verdictFrom = (data) => ({
  correct: data.correct,
  yes_or_no: data.correct ? "Yes" : "No",
  majority: data.majority,
  solution: data.solution,
  verdict_truth: data.verdict_truth,
  vote_reason: data.vote_reason,
  level: data.level,
  next_level: data.correct ? (data.level || 1) + 1 : null,
});

export default function App() {
  const [auth, setAuth] = useState(() => read(localStorage, AUTH_KEY));
  const [savedSession] = useState(() => (auth?.token ? read(sessionStorage, STORAGE_KEY) : null));
  const [authMode, setAuthMode] = useState("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  const [screen, setScreen] = useState(savedSession?.gameId && savedSession?.playerId ? "lobby" : "home");
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [muted, setMutedState] = useState(loadMuted);
  const [scenarios, setScenarios] = useState([]);
  const [scenarioId, setScenarioId] = useState("manor_poison");
  const [joinGameId, setJoinGameId] = useState("");
  const [expectedPlayers, setExpectedPlayers] = useState(1);
  const [gameId, setGameId] = useState(savedSession?.gameId ?? null);
  const [playerId, setPlayerId] = useState(savedSession?.playerId ?? null);
  const [lobby, setLobby] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [hears, setHears] = useState(false);

  const [agentId, setAgentId] = useState("prosecution");
  const [messages, setMessages] = useState([]);
  const [evidence, setEvidence] = useState([]);
  const [verdict, setVerdict] = useState(null);
  const [verdictOpen, setVerdictOpen] = useState(false);
  const [status, setStatus] = useState("lobby");
  const [debateRound, setDebateRound] = useState(0);
  const [questionsAsked, setQuestionsAsked] = useState(0);
  const [asked, setAsked] = useState("");
  const [votes, setVotes] = useState("");
  const [voted, setVoted] = useState(null);
  const [teamChat, setTeamChat] = useState([]);
  const [chatDraft, setChatDraft] = useState("");
  const [connection, setConnection] = useState("connecting");
  const [socketKey, setSocketKey] = useState(0);
  const failures = useRef(0);
  const wsRef = useRef(null);
  const rolesOf = useRef(new Map());
  const focusOf = useRef(new Map());
  const quality = useStage((s) => s.quality);

  const playerName = auth?.username || "Juror";
  const authToken = auth?.token;
  const selected = scenarios.find((s) => s.id === scenarioId);
  const view = authToken ? screen : "auth";
  const caseStage = view === "home" ? selected?.stage : lobby?.stage;

  // -- keep the 3D stage in step with the interface ---------------------------

  useEffect(() => {
    const scene = { auth: "door", home: "desk", lobby: "dock", play: verdict ? "verdict" : "trial" }[view];
    stage.set({ scene, verdict });
    if (view !== "play") stage.set({ focus: null, speaking: null, line: null, thinking: null, inspecting: null });
  }, [view, verdict]);
  useEffect(() => {
    if (caseStage) stage.set({ mood: caseStage.mood, cast: view === "home" ? null : caseStage.cast });
    if (view === "play" && caseStage) ambience.start(caseStage.mood);
    else ambience.stop();
  }, [caseStage, view]);
  useEffect(() => {
    // Fetch the people of the chosen case while its file is being read.
    if (view === "home" && selected?.stage) import("./stage/Stage.jsx").then((m) => m.preloadCast(selected.stage.cast));
  }, [view, selected]);
  useEffect(() => {
    stage.set({ cases: scenarios, caseId: scenarioId, pickCase: setScenarioId });
  }, [scenarios, scenarioId]);
  useEffect(() => {
    stage.set({ exhibits: evidence, exhibitsFor: lobby?.scenario_id ?? null });
  }, [evidence, lobby?.scenario_id]);
  useEffect(() => {
    stage.set({
      selected: agentId,
      pickable: status === "questioning",
      pickCounsel: (role) => {
        setAgentId(role);
        if (!speech.busy) stage.set({ focus: role });
      },
      inspect: (id) => stage.set({ inspecting: id }),
    });
  }, [agentId, status]);
  useEffect(() => speech.setMuted(muted), [muted]);

  const authHeaders = useCallback(() => {
    const headers = { "Content-Type": "application/json" };
    if (authToken) headers.Authorization = `Bearer ${authToken}`;
    return headers;
  }, [authToken]);

  const resetTrial = useCallback(() => {
    speech.stop();
    setStatus("lobby");
    setDebateRound(0);
    setQuestionsAsked(0);
    setMessages([]);
    setEvidence([]);
    setVerdict(null);
    setVerdictOpen(false);
    setVotes("");
    setVoted(null);
    setAsked("");
    setTeamChat([]);
    setChatDraft("");
    setError(null);
    setOptionsOpen(false);
  }, []);

  const leaveChamber = useCallback(() => {
    sessionStorage.removeItem(STORAGE_KEY);
    resetTrial();
    setScreen("home");
    setGameId(null);
    setPlayerId(null);
    setLobby(null);
  }, [resetTrial]);

  const signOut = useCallback(() => {
    localStorage.removeItem(AUTH_KEY);
    leaveChamber();
    setAuth(null);
  }, [leaveChamber]);

  const refreshScenarios = useCallback(async (signal) => {
    try {
      const res = await fetch(`${API_HTTP}/scenarios`, {
        headers: authToken ? { Authorization: `Bearer ${authToken}` } : {},
        signal,
      });
      if (!res.ok) throw new Error(await readHttpWarning(res));
      const list = await res.json();
      if (signal?.aborted) return;
      setScenarios(list);
      const firstOpen = list.find((s) => s.unlocked !== false) || list[0];
      if (firstOpen) {
        setScenarioId((current) =>
          list.some((s) => s.id === current && s.unlocked !== false) ? current : firstOpen.id);
      }
    } catch (e) {
      if (!signal?.aborted) setError(formatWarning(e.message || e || "Failed to load scenarios"));
    }
  }, [authToken]);

  // Restore auth
  useEffect(() => {
    if (!auth?.token) return undefined;
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(`${API_HTTP}/auth/me`, { headers: { Authorization: `Bearer ${auth.token}` } });
        if (cancelled) return;
        if (!res.ok) {
          signOut();
          return;
        }
        const next = toAuth(await res.json());
        setAuth(next);
        localStorage.setItem(AUTH_KEY, JSON.stringify(next));
      } catch {
        /* keep cached auth offline */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    fetch(`${API_HTTP}/voice/config`)
      .then((res) => (res.ok ? res.json() : {}))
      .then((config) => setHears(Boolean(config.hear)))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!authToken) return undefined;
    const controller = new AbortController();
    queueMicrotask(() => {
      if (!controller.signal.aborted) refreshScenarios(controller.signal);
    });
    return () => controller.abort();
  }, [authToken, refreshScenarios]);

  // The briefing polls so newly seated jurors appear. In the trial the socket
  // carries everything, so one read on entry is enough.
  useEffect(() => {
    if (!gameId || (screen !== "lobby" && screen !== "play")) return undefined;
    let cancelled = false;
    const poll = async () => {
      try {
        const res = await fetch(`${API_HTTP}/games/${gameId}/state`);
        if (!res.ok) throw new Error(await readHttpWarning(res));
        const data = await res.json();
        if (cancelled) return;
        setLobby(data);
        if (data.status === "finished" && data.correct != null) {
          setVerdict((previous) => previous || verdictFrom(data));
        }
      } catch (e) {
        if (!cancelled) setError(formatWarning(e.message || e));
      }
    };
    poll();
    const id = screen === "lobby" ? setInterval(poll, 2000) : null;
    return () => {
      cancelled = true;
      if (id) clearInterval(id);
    };
  }, [gameId, screen]);

  // -- the live trial ------------------------------------------------------------

  const onMessage = useCallback(({ type, payload = {} }) => {
    const update = (id, change) =>
      setMessages((list) => list.map((m) => (m.id === id ? { ...m, ...change(m) } : m)));

    if (type === "history") {
      const past = (payload.transcript || []).flatMap((entry) => {
        if (entry.kind === "evidence") return [];
        const said = {
          id: crypto.randomUUID(),
          role: entry.kind,
          agentId: entry.agent_id,
          text: entry.text,
          segments: entry.segments,
        };
        return entry.kind === "qa"
          ? [{ id: crypto.randomUUID(), role: "you", agentId: entry.agent_id, name: entry.player_name, text: entry.question }, said]
          : [said];
      });
      setMessages(past);
      setEvidence(payload.evidence_revealed || []);
      setStatus(payload.status || "lobby");
      setDebateRound(payload.debate_round || 0);
      setQuestionsAsked(payload.questions_asked || 0);
      if (Array.isArray(payload.team_chat)) setTeamChat(payload.team_chat);
      if (payload.status === "finished" && payload.correct != null) {
        setVerdict((previous) => previous || verdictFrom(payload));
        setVerdictOpen(true);
      }
      setConnection("connected");
      failures.current = 0;
      if (payload.opening && !past.length && !speech.busy) {
        cue("gavel", 2);
        ambience.gavel(2);
        perform("judge", payload.opening.segments);
      }
    } else if (type === "speech_start") {
      const { turn_id: id, agent_id: role, kind, about } = payload;
      if (kind === "bench") {
        if (about === "exhibit") ambience.cue();
        if (about === "vote" || about === "verdict") {
          cue("gavel", about === "vote" ? 2 : 3);
          ambience.gavel(about === "vote" ? 2 : 3);
        }
      } else {
        setMessages((list) => [
          ...list,
          ...(kind === "qa"
            ? [{ id: `${id}:q`, role: "you", agentId: role, name: payload.player_name, text: payload.question }]
            : []),
          { id, role: kind, agentId: role, text: "", segments: [] },
        ]);
        // Counted from the first word, so "next" always means the one after this.
        if (kind === "argument") setDebateRound(payload.debate_round);
        if (kind === "qa") {
          setAsked(payload.question);
          stage.set({ thinking: role, focus: role });
        }
      }
      focusOf.current.set(id, about === "exhibit" ? "exhibits" : undefined);
      rolesOf.current.set(id, role);
      speech.begin({ id, role, queue: Boolean(payload.queue) });
    } else if (type === "speech_segment") {
      const { turn_id: id, ...segment } = payload;
      addSegment(id, rolesOf.current.get(id), segment, { focus: focusOf.current.get(id) });
      update(id, (m) => ({ text: `${m.text} ${segment.text}`.trim(), segments: [...m.segments, segment] }));
    } else if (type === "speech_end") {
      speech.end(payload.turn_id);
      rolesOf.current.delete(payload.turn_id);
      focusOf.current.delete(payload.turn_id);
    } else if (type === "speech_failed") {
      speech.stop();
      stage.set({ thinking: null, focus: null });
      setMessages((list) => list.filter((m) => !m.id.startsWith(payload.turn_id)));
    } else if (type === "argument") {
      setDebateRound(payload.debate_round || 0);
      setStatus(payload.status || "debating");
    } else if (type === "agent_reply") {
      setQuestionsAsked((n) => payload.questions_asked ?? n + 1);
    } else if (type === "evidence_revealed") {
      setEvidence(payload.items || []);
    } else if (type === "status") {
      if (payload.status) setStatus(payload.status);
      if (typeof payload.debate_round === "number") setDebateRound(payload.debate_round);
      if (payload.status === "voting") stage.set({ focus: "vote", inspecting: null });
    } else if (type === "vote_progress") {
      setVotes(`${payload.vote_count} of ${payload.expected_voters} votes in`);
    } else if (type === "verdict") {
      setStatus("finished");
      setVerdict(payload);
      cue("lightning", 1);
      ambience.thunder(0.9, 0.25);
      // Let the judge say it before the paperwork appears.
      setTimeout(() => setVerdictOpen(true), reducedMotion() ? 0 : 5200);
      refreshScenarios();
    } else if (type === "team_chat") {
      setTeamChat((prev) => (prev.some((m) => m.id === payload.id) ? prev : [...prev, payload]));
    } else if (type === "error") {
      stage.set({ thinking: null });
      setError(formatWarning(payload.detail ?? payload, payload.cooldown));
    }
  }, [refreshScenarios]);

  useEffect(() => {
    if (screen !== "play" || !gameId || !playerId) return undefined;
    const ws = new WebSocket(`${API_WS}/ws/${gameId}/${playerId}`);
    wsRef.current = ws;
    let retry = null;
    ws.onmessage = (event) => onMessage(JSON.parse(event.data));
    ws.onclose = () => {
      const wait = RETRY_DELAYS[failures.current];
      failures.current += 1;
      setConnection(wait ? "retrying" : "lost");
      if (wait) retry = setTimeout(() => setSocketKey((n) => n + 1), wait);
    };
    return () => {
      clearTimeout(retry);
      ws.onmessage = ws.onclose = null;
      ws.close();
      wsRef.current = null;
    };
  }, [screen, gameId, playerId, onMessage, socketKey]);

  const send = useCallback((payload) => {
    if (wsRef.current?.readyState !== WebSocket.OPEN) return false;
    setError(null);
    wsRef.current.send(JSON.stringify(payload));
    return true;
  }, []);

  const nextArgument = useCallback(() => {
    speech.unlock();
    const role = debateRound % 2 ? "defense" : "prosecution";
    if (stage.get().thinking) return;
    if (!send({ type: "next_argument", debate_round: debateRound })) return;
    setAsked("");
    speech.stop();
    stage.set({ thinking: role, focus: role });
  }, [debateRound, send]);

  const askCounsel = useCallback(({ text, tone }) => {
    if (questionsAsked >= MAX_QUESTIONS) return false;
    if (!send({ type: "question", agent_id: agentId, text, ...(tone ? { tone } : {}) })) return false;
    speech.stop();
    setAsked(text);
    stage.set({ thinking: agentId, focus: agentId, inspecting: null });
    return true;
  }, [agentId, questionsAsked, send]);

  // -- account and session -----------------------------------------------------------

  async function attemptAction(action) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(formatWarning(e.message || e));
    } finally {
      setBusy(false);
    }
  }
  async function post(path, body) {
    const res = await fetch(`${API_HTTP}${path}`, { method: "POST", headers: authHeaders(), body: JSON.stringify(body) });
    if (!res.ok) throw new Error(await readHttpWarning(res));
    return res.json();
  }

  const submitAuth = (event) => {
    event.preventDefault();
    attemptAction(async () => {
      const next = toAuth(await post(authMode === "signup" ? "/auth/signup" : "/auth/login", { username: username.trim(), password }));
      localStorage.setItem(AUTH_KEY, JSON.stringify(next));
      setAuth(next);
      setPassword("");
    });
  };

  async function takeSeat(id, game) {
    const player = await post(`/games/${id}/join`, {});
    resetTrial();
    setGameId(id);
    setPlayerId(player.player_id);
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ gameId: id, playerId: player.player_id }));
    setLobby(game ? { ...game, status: "lobby", players: [player.player_name || playerName] } : null);
    setScreen("lobby");
  }
  const createGame = () =>
    attemptAction(async () => {
      const game = await post("/games", { scenario_id: scenarioId, expected_players: Number(expectedPlayers) || 1 });
      await takeSeat(game.game_id, game);
    });
  const joinExisting = () => attemptAction(() => takeSeat(joinGameId.trim()));

  function enterCourt() {
    speech.unlock();
    speech.resetCast();
    setError(null);
    setConnection("connecting");
    failures.current = 0;
    setScreen("play");
  }
  function toggleSound() {
    speech.unlock();
    setMuted(!muted);
    setMutedState(!muted);
  }
  function chooseQuality(value) {
    stage.set({ quality: value, qualityPinned: true });
    try {
      localStorage.setItem("courtroom_quality", value);
    } catch {
      /* storage can be blocked */
    }
  }

  const phase =
    screen === "lobby" ? "Briefing"
      : { questioning: "Questions", voting: "Vote", finished: "Closed" }[status] ?? "Arguments";
  const nextScenario = verdict?.next_level
    ? scenarios.find((s) => s.level === verdict.next_level && s.unlocked !== false)
    : null;

  return (
    <div className={`app view-${view}`}>
      <Suspense fallback={<div className="stage stage-still" aria-hidden="true" />}>
        <Stage />
      </Suspense>
      <Curtain />

      <header className="topbar">
        <div className="brand"><span className="seal" aria-hidden="true"><Scale /></span><span>The Docket</span></div>
        {authToken && screen !== "home" && (
          <div className="case-chip"><strong>{lobby?.title || "Court session"}</strong><em>{phase}</em></div>
        )}
        <div className="juror-meta">
          <button type="button" className="round" aria-label={muted ? "Turn sound on" : "Turn sound off"} title={muted ? "Turn sound on" : "Turn sound off"} onClick={toggleSound}>
            {muted ? <VolumeX aria-hidden="true" /> : <Volume2 aria-hidden="true" />}
          </button>
          {authToken && (
            <button type="button" className="round" aria-label="Quick options" aria-expanded={optionsOpen} aria-haspopup="dialog" onClick={() => setOptionsOpen(true)}>
              <SlidersHorizontal aria-hidden="true" />
            </button>
          )}
        </div>
      </header>

      {view === "auth" && (
        <AuthPanel
          mode={authMode}
          setMode={(mode) => { setAuthMode(mode); setError(null); }}
          username={username} setUsername={setUsername}
          password={password} setPassword={setPassword}
          busy={busy} error={error} onSubmit={submitAuth}
        />
      )}
      {view === "home" && (
        <CasesPanel
          scenarios={scenarios} scenarioId={scenarioId} setScenarioId={setScenarioId}
          expectedPlayers={expectedPlayers} setExpectedPlayers={setExpectedPlayers}
          joinGameId={joinGameId} setJoinGameId={setJoinGameId}
          busy={busy} error={error} onOpen={createGame} onJoin={joinExisting}
        />
      )}
      {view === "lobby" && (
        <BriefPanel lobby={lobby} gameId={gameId} error={error} onEnter={enterCourt} onLeave={leaveChamber} />
      )}
      {view === "play" && (
        <TrialHud
          lobby={lobby} connection={connection} error={error} setError={setError}
          status={status} debateRound={debateRound} messages={messages} evidence={evidence}
          agentId={agentId} setAgentId={setAgentId} hears={hears} authToken={authToken}
          onAsk={askCounsel}
          onSend={(payload) => {
            if (payload.type === "cast_vote") setVoted(payload.vote);
            return send(payload);
          }}
          onNext={nextArgument} asked={asked}
          teamChat={teamChat} chatDraft={chatDraft} setChatDraft={setChatDraft}
          onSendChat={() => {
            const text = chatDraft.trim();
            if (text && send({ type: "team_chat", text })) setChatDraft("");
          }}
          questionsAsked={questionsAsked} maxQuestions={MAX_QUESTIONS} votes={votes} voted={voted}
          playerName={playerName}
        />
      )}

      {authToken && (
        <QuickOptions
          open={optionsOpen} onClose={() => setOptionsOpen(false)}
          screen={screen} status={status} connected={connection === "connected"}
          expectedPlayers={expectedPlayers} setExpectedPlayers={setExpectedPlayers}
          joinGameId={joinGameId} setJoinGameId={setJoinGameId}
          questionsAsked={questionsAsked} maxQuestions={MAX_QUESTIONS} busy={busy}
          onOpenCourt={createGame} onJoin={joinExisting} onLeave={leaveChamber} onSignOut={signOut}
          onNextArgument={() => { nextArgument(); setOptionsOpen(false); }}
          onCallVote={() => { send({ type: "call_vote" }); setOptionsOpen(false); }}
          scenarioLocked={selected?.unlocked === false}
          quality={quality} onQuality={chooseQuality}
        />
      )}

      {verdict && verdictOpen && (
        <VerdictSheet
          verdict={verdict} nextScenario={nextScenario}
          onNext={() => { setScenarioId(nextScenario.id); leaveChamber(); }}
          onBack={() => { leaveChamber(); refreshScenarios(); }}
        />
      )}
    </div>
  );
}

/** Covers the first frames until the courtroom is lit. */
function Curtain() {
  const ready = useStage((s) => s.ready);
  return <div className={`curtain ${ready ? "up" : ""}`} aria-hidden="true"><Scale /></div>;
}

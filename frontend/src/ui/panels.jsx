import { DoorOpen, Gavel, LockKeyhole, MapPin, UsersRound } from "lucide-react";

export function AuthPanel({ mode, setMode, username, setUsername, password, setPassword, busy, error, onSubmit }) {
  return (
    <main className="screen door">
      <div className="headline">
        <h1>Take your seat on the jury.</h1>
        <p>Hear both sides, question counsel out loud, and deliver a verdict.</p>
      </div>
      <form className="sheet" onSubmit={onSubmit}>
        <h2>{mode === "signup" ? "Join the jury" : "Welcome back"}</h2>
        <div className="auth-tabs">
          {[["login", "Sign in"], ["signup", "New juror"]].map(([id, label]) => (
            <button key={id} type="button" aria-pressed={mode === id} onClick={() => setMode(id)}>{label}</button>
          ))}
        </div>
        {error && <p className="banner error" role="alert">{error}</p>}
        <label>
          Juror name
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required minLength={2} maxLength={40} />
        </label>
        <label>
          Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "signup" ? "new-password" : "current-password"} required minLength={6} />
        </label>
        <button className="primary" type="submit" disabled={busy}>
          <DoorOpen aria-hidden="true" />
          {busy ? "Checking…" : mode === "signup" ? "Create account" : "Enter the docket"}
        </button>
      </form>
    </main>
  );
}

export function CasesPanel({ scenarios, scenarioId, setScenarioId, expectedPlayers, setExpectedPlayers, joinGameId, setJoinGameId, busy, error, onOpen, onJoin }) {
  const selected = scenarios.find((s) => s.id === scenarioId);
  const locked = selected?.unlocked === false;
  return (
    <main className="screen desk">
      <div className="sheet cases">
        <h1>Case files</h1>
        {error && <p className="banner error" role="alert">{error}</p>}
        {!scenarios.length && !error && <p role="status">Loading cases…</p>}
        <div className="case-tabs" role="group" aria-label="Choose a case">
          {scenarios.map((s) => {
            const shut = s.unlocked === false;
            return (
              <button key={s.id} type="button" aria-pressed={s.id === scenarioId} disabled={shut} onClick={() => setScenarioId(s.id)}
                title={shut ? "Clear the previous level first" : s.title}>
                {shut && <LockKeyhole aria-hidden="true" />}Level {s.level}
              </button>
            );
          })}
        </div>
        {selected && (
          <article className="case-brief">
            <h2>{selected.title}</h2>
            <p className="where"><MapPin aria-hidden="true" />{selected.setting}</p>
            <p>{selected.case_summary}</p>
          </article>
        )}
        <form className="open-form" onSubmit={(event) => { event.preventDefault(); onOpen(); }}>
          <label>
            Jurors
            <input type="number" min={1} max={12} required value={expectedPlayers} onChange={(e) => setExpectedPlayers(e.target.value)} />
          </label>
          <button className="primary" type="submit" disabled={busy || locked || !selected}>
            <Gavel aria-hidden="true" />{busy ? "Please wait…" : "Open court"}
          </button>
        </form>
        <form className="join-form" onSubmit={(event) => { event.preventDefault(); onJoin(); }}>
          <label>
            Join friends with a docket ID
            <input value={joinGameId} onChange={(e) => setJoinGameId(e.target.value)} placeholder="abc123def0" />
          </label>
          <button className="secondary" type="submit" disabled={busy || !joinGameId.trim()}>
            <UsersRound aria-hidden="true" />Join
          </button>
        </form>
      </div>
    </main>
  );
}

export function BriefPanel({ lobby, gameId, error, onEnter, onLeave }) {
  if (!lobby) {
    return (
      <main className="screen dock">
        <div className="sheet">
          <h1 role="status">{error ? "Session unavailable" : "Opening case file…"}</h1>
          {error && <p className="banner error" role="alert">{error}</p>}
          <button className="secondary" onClick={onLeave}>Back to cases</button>
        </div>
      </main>
    );
  }
  return (
    <main className="screen dock">
      <article className="sheet brief">
        <h1>{lobby.title}</h1>
        <p className="lead">{lobby.charge}</p>
        <p>{lobby.case_summary}</p>
        <dl className="people">
          <div><dt>Accused</dt><dd>{lobby.defendant?.name}</dd></div>
          <div className="prosecution"><dt>Prosecution</dt><dd>{lobby.prosecution?.name}<small>{lobby.prosecution?.persona}</small></dd></div>
          <div className="defense"><dt>Defense</dt><dd>{lobby.defense?.name}<small>{lobby.defense?.persona}</small></dd></div>
        </dl>
        <p className="hint">
          Jury: {(lobby.players || []).join(", ") || "you"}. Friends can join with docket ID <code>{gameId}</code>
        </p>
        {error && <p className="banner error" role="alert">{error}</p>}
        <div className="row">
          <button className="primary" onClick={onEnter}><DoorOpen aria-hidden="true" />Enter courtroom</button>
          <button className="secondary" onClick={onLeave}>Back to cases</button>
        </div>
      </article>
    </main>
  );
}

# AI courtroom mystery

A 3D courtroom you play from the jury box. Counsel argue out loud with real
emotion, and you can question them with your own voice.

FastAPI + Redis + LangGraph, React Three Fiber. Two counsel agents (**prosecution** vs **defense**)
argue an authored case; jurors ask questions, then vote **Guilty / Not guilty**.
The server answers **Yes** or **No** depending on whether the majority matches
the hidden `verdict_truth`.

## Loop

1. Pick a **level** (`GET /scenarios`) and create/join a game.
2. **Debate** — `next_argument` alternates prosecution / defense speeches.
3. **Questioning** — ask either counsel; evidence may unlock.
4. **Call the vote** → everyone `cast_vote`.
5. When all jurors have voted → **verdict** (`Yes` / `No` + solution).

## Layout

```
content/scenarios/     Authored JSON levels (3 shipped)
app/
  main.py              Routes + WS loop (history, rate limits)
  models.py            Courtroom GameState + WS schemas
  scenarios.py         Loader / public views
  public_views.py      Serialization that never leaks secrets early
  llm.py               OpenAI counsel calls
  redis_state.py       Lobby state, TTL, rate limits, pub/sub publish
  ws_manager.py        Local sockets + Redis pub/sub fan-out
  agents/counsel_agent.py
  graph/               Debate / Q&A / vote nodes + SQLite checkpointer
  speech.py            Model stream -> emotion-tagged sentences
  turns.py             Live speech, next argument prepared early, the judge's lines
  voice/               Speaking and listening (see Voices)
  tts/                 Emotion taxonomy, Azure SSML engine
scripts/ws_client.py
scripts/load_test.py
frontend/src/
  stage/               3D courtroom: room, cast, camera, light, weather, exhibits
  voice/               Speech player, lip sync, microphone, room sound
  ui/                  Subtitles, composer, panels
tools/                 Rebuild the 3D assets and the voices
tests/
```

## Run

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set OPENAI_API_KEY (required)
python -m app.voice.setup   # free voices, about 260 MB, once
brew services start redis && redis-cli ping

uvicorn app.main:app --reload
cd frontend && npm install && npm run dev
```

CLI: `python scripts/ws_client.py --scenario manor_poison`

Load test (API + Redis + live models — this spends tokens):

```bash
python scripts/load_test.py --games 10 --players 2 --debate 2
```

## Model routing

| Role | Default |
|------|---------|
| Prosecution | OpenAI (`OPENAI_COUNSEL_MODEL`, slightly lower temperature) |
| Defense | Same OpenAI model, slightly higher temperature |

## Voices

Free, with no key and no quota. Everything runs on your own CPU.

- **Speaking:** counsel's model tags each sentence, such as `[indignant:3]`. Each
  character has one base recording that fixes who they are. Every emotion joins an
  acted excerpt by the same actor to that base, so the delivery changes and the
  person does not. The same tag drives the mocap clip, the face and the camera.
- **One clock:** lips, hands, face, captions and camera all follow the moment of the
  line that is leaving the speakers, allowing for the delay of wireless headphones.
  The server says how each word is pronounced (`app/voice/mouth.py`), the page hears
  when each sound comes (`frontend/src/voice/align.js`), and motion capture is paced
  so that gestures land on stressed words (`frontend/src/stage/body.js`).
- **One character, one voice:** a character also keeps the engine they were first
  heard in. If a line's audio fails twice, it is shown as a caption rather than
  spoken by a stranger.
- **Listening:** SenseVoice writes down the question, and a small classifier reads
  the tone it was asked in. Counsel is told how you sounded and answers to that.
  On speakers it has never heard it is right about 70% of the time on acted lines
  and 52-55% on spontaneous speech, out of six tones (guessing would be 17%). When
  unsure it says nothing.

`VOICE_ENGINE=auto` picks the best engine the server can run:

| Engine | Needs | Notes |
|---|---|---|
| `local` | `python -m app.voice.setup`, about 1.1 GB of memory (1.5 GB with listening), 2 CPU cores | Speaks about twice as fast as real time on 2 cores, so plan on 2 games talking at once |
| `azure` | `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` | Free tier: 20 lines a minute, about one game at a time |
| `browser` | Nothing | The player's own browser voice, with speed and pitch bent by emotion |

Without the listening model the microphone falls back to the browser's own speech
recognition (Chrome, Edge, Safari), and no tone is read. Browsers only allow the
microphone on `https://` or `localhost`.

## Speed

- Words are streamed: a sentence is shown and voiced while the next is written.
- The next argument is written and voiced while the current one is being heard.
  This costs at most one unused reply per game. `PREPARE_NEXT_ARGUMENT=0` stops it.
- Model calls no longer block the server, so games do not wait for each other.

## 3D stage

React Three Fiber, WebGL 2. Lamp and window light are baked apart and mixed live,
so the storm can flash and the lamps can dim for the verdict at almost no cost.
Quality is chosen from the device and steps down if frames drop. It can be set
under Quick options, or with `?quality=low|medium|high`. Without WebGL the game
still plays over a still image.

A scenario picks its people and weather with a `stage` block:

```json
"stage": {
  "mood": "storm",
  "cast": {"judge": "judge", "prosecution": "vale", "defense": "okonkwo", "defendant": "crowe"}
}
```

Moods: `storm`, `orbit`, `snow`. Counsel: `vale`, `okonkwo`, `cho`, `mendez`, `shah`,
`ito`. Accused: `crowe`, `park`, `bell`. To make more, see `tools/`. Licences are in
[CREDITS.md](CREDITS.md).

## Phases 4–6 features

- **Reconnect**: WS sends `history` on connect; lobby polls public state; `sessionStorage` in UI.
- **Vote completion**: finishes when `len(votes) >=` live Redis player count; ties → **No** (`vote_reason: tie`).
- **TTL**: Redis keys expire (`GAME_TTL_SECONDS`, default 24h).
- **Rate limits**: per-player question cooldown (default 2s) and argument/vote cooldowns.
- **Security**: injection block in counsel prompts + output filter; public APIs strip `verdict_truth` / `brief` / `solution` until finished.
- **SQLite checkpointer**: `CHECKPOINT_DB=data/checkpoints.db`
- **Redis pub/sub** broadcasts for multi-worker WS fan-out.

## Tests

```bash
pytest -q
```

## Docker / host

One container serves the API, WebSocket, and built UI. Redis is separate.

Local:

```bash
cp .env.example .env   # set OPENAI_API_KEY
docker compose up --build
```

Open http://localhost:8080

**Render:** this repo includes `render.yaml`. In the [Render dashboard](https://dashboard.render.com) choose **New → Blueprint**, point it at the GitHub repo, and set `OPENAI_API_KEY` when prompted. After deploy, the public URL is the game.
Render's 512 MB instances are too small for the local voices, so the game uses Azure (if its key is set) or browser voices there. Pick an instance with 2 GB or more to hear the full cast.

**VPS:** copy the repo, set `.env`, run `docker compose up --build -d`, put a TLS reverse proxy in front of port 8080.

## Levels shipped

| id | Level | Truth |
|----|-------|-------|
| `manor_poison` | 1 | guilty |
| `station_sabotage` | 2 | not_guilty |
| `gallery_theft` | 3 | guilty |

/** Map API / WS error payloads to a single juror-facing warning. */
export function formatWarning(detail, cooldown) {
  const raw = detail;
  let code = raw;
  if (raw && typeof raw === "object") {
    if (typeof raw.detail === "string") code = raw.detail;
    else if (Array.isArray(raw.detail) || Array.isArray(raw)) code = "validation_error";
    else code = JSON.stringify(raw);
  }
  code = String(code ?? "unknown").trim();

  const unquoted = code.replace(/^"+|"+$/g, "");
  try {
    const parsed = JSON.parse(code);
    if (typeof parsed === "string") code = parsed;
    else if (parsed && typeof parsed.detail === "string") code = parsed.detail;
    else if (Array.isArray(parsed)) code = "validation_error";
  } catch {
    code = unquoted;
  }

  const wait =
    typeof cooldown === "number" && cooldown > 0
      ? ` Please wait about ${cooldown} second${cooldown === 1 ? "" : "s"}.`
      : "";

  const messages = {
    llm_unavailable:
      "Counsel cannot speak until the court has a valid OpenAI API key with credit in .env. Check the key, then restart the server.",
    internal_error:
      "The court ran into an unexpected problem. Please try that action again in a moment.",
    history_failed:
      "The court could not restore the trial transcript. Refresh or rejoin the session.",
    rate_limited: `The court asks you to slow down.${wait || " Please wait a few seconds before trying again."}`,
    unauthorized:
      "Your seat in this gallery is no longer valid. Rejoin the docket from the home screen.",
    "game not found":
      "This docket could not be found. Check the session id, or open a new court.",
    validation_error:
      "That request was incomplete or invalid. Check your question or vote and try again.",
    game_full: "This gallery is full. Join another docket or open a new court.",
    "scenario not found": "That case file is not on the docket. Choose another scenario.",
    level_locked:
      "That level is sealed. Clear the previous case before the court will hear this one.",
    login_required: "Sign in to open court.",
    invalid_credentials: "That name or password was not recognized.",
    username_taken: "That juror name is already on the roll. Choose another.",
    invalid_token: "Your session expired. Sign in again.",
    nothing_heard: "The court did not catch that. Move closer to the microphone and try again.",
    recording_too_long: "That question was too long to hear in one breath. Try a shorter one.",
    voice_unavailable: "The court cannot listen right now. Type your question instead.",
    question_limit:
      "The gallery has used all seven questions for this case. Call the vote when you are ready.",
    "WebSocket error":
      "The live connection to the court faltered. Check your network, then re-enter the courtroom.",
    Disconnected:
      "You were disconnected from the courtroom. Re-enter when you are ready to continue.",
    "Failed to fetch":
      "Could not reach the court server. Check that the API is running, then try again.",
    NetworkError:
      "Could not reach the court server. Check your connection and try again.",
  };

  const lower = String(code).toLowerCase();
  for (const [key, msg] of Object.entries(messages)) {
    if (lower === key.toLowerCase() || lower.includes(key.toLowerCase())) {
      return msg;
    }
  }

  if (
    lower.startsWith("{") ||
    lower.startsWith("[") ||
    lower.includes("traceback") ||
    lower.includes("exception")
  ) {
    return "Something went wrong in the courtroom. Please try again.";
  }

  if (code.length <= 120 && !/[_-]{2,}/.test(code) && /[a-zA-Z]/.test(code) && !/^\w+$/.test(code)) {
    return code;
  }

  return "Something went wrong in the courtroom. Please try again.";
}

export async function readHttpWarning(res) {
  let body = "";
  try {
    body = await res.text();
  } catch {
    body = "";
  }
  let detail = body;
  try {
    const parsed = JSON.parse(body);
    detail = parsed.detail ?? parsed;
  } catch {
    /* keep raw text */
  }
  if (res.status === 429) return formatWarning("rate_limited");
  if (res.status === 401) {
    return formatWarning(
      typeof detail === "string" ? detail : "invalid_credentials"
    );
  }
  if (res.status === 409) return formatWarning("username_taken");
  if (res.status === 404) {
    return formatWarning(
      typeof detail === "string" && detail.toLowerCase().includes("scenario")
        ? "scenario not found"
        : "game not found"
    );
  }
  if (res.status === 403) {
    if (typeof detail === "string" && detail.toLowerCase().includes("level")) {
      return formatWarning("level_locked");
    }
    return formatWarning("game_full");
  }
  return formatWarning(detail);
}

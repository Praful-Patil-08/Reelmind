import { $, api, readSession, writeSession } from "./study-common.js";

export function beginInquiry(prompt, context) {
  if (!writeSession("reelmind.pending-inquiry", { prompt, context })) {
    throw new Error("This browser could not start the search.");
  }
  location.assign("/search/progress");
}

export function captureRetrieved(items, append = false) {
  const prior = append ? readSession("reelmind.retrieved", []) : [];
  const unique = new Map([...prior, ...items].map((item) => [item.reel_id, item]));
  writeSession("reelmind.retrieved", [...unique.values()].slice(0, 240));
}

export function mountPrompt({ label, placeholder, submit, progress = false }) {
  const root = $("study-prompt");
  root.classList.toggle("composer-docked", location.pathname !== "/");
  root.innerHTML = `
    <form class="composer" id="study-search">
      <input id="study-prompt-input" maxlength="512" autocomplete="off" required>
      <div class="bottom">
        <span class="scope"><svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor"><path d="M2 3h4l2 2h6v9H2z"/><path d="M5 8h6m-6 3h4"/></svg><span id="study-prompt-scope"></span></span>
        <button class="send" aria-label="Send request" type="submit"><svg aria-hidden="true" width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M10 15V5m-5 5 5-5 5 5"/></svg></button>
      </div>
    </form>
    <p class="notice" role="status" id="study-prompt-message"></p>`;
  const form = $("study-search");
  const field = $("study-prompt-input");
  const message = $("study-prompt-message");
  const button = form.querySelector("button");
  const scope = $("study-prompt-scope");
  field.placeholder = placeholder;
  field.setAttribute("aria-label", placeholder.replace(/…$/, ""));
  scope.textContent = label;
  field.disabled = button.disabled = progress;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const prompt = field.value.trim();
    if (!prompt || button.disabled) return;
    button.disabled = true;
    form.setAttribute("aria-busy", "true");
    message.textContent = "Working on your request…";
    try {
      await submit(prompt);
      if (field.value.trim() === prompt) field.value = "";
      message.textContent = "";
    } catch (error) {
      message.textContent = error.message || "ReelMind could not complete the request.";
    } finally {
      form.setAttribute("aria-busy", "false");
      button.disabled = false;
    }
  });
  return {
    setScope(value) { scope.textContent = value; },
    fill(value) { field.value = value; },
  };
}

export function scopedPrompt(scope, prompt, options = {}) {
  return api("/api/study", { scope, prompt, ...options });
}

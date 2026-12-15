import { setAskContext } from "./study-ask.js";
import { action, api, el, heading, initBackButton, link, original, page, query, readSession, row, status, storageKey, writeSession } from "./study-common.js";
import { captureRetrieved, savedReelSearch } from "./study-prompt.js";

async function searchProgress() {
  document.title = "Searching the archive | ReelMind";
  const pending = readSession("reelmind.pending-inquiry");
  setAskContext({
    key: "search",
    label: pending?.context ? "Search results" : "Entire library",
    scope: "homepage",
    filters: pending?.context,
    placeholder: "Ask about your saved reels…",
  });
  const panel = el("div", "loading");
  const indicator = el("span", "loading-indicator");
  indicator.setAttribute("aria-hidden", "true");
  const title = el("h1", "", "Looking through your archive…");
  const notice = status();
  const cancel = link("Cancel", "/", "back");
  panel.append(indicator, title, notice, cancel);
  page.append(panel);

  if (!pending?.prompt?.trim()) {
    indicator.hidden = true;
    title.textContent = "Find a saved reel.";
    notice.after(savedReelSearch());
    cancel.textContent = "Return to Curiosity";
    return;
  }
  sessionStorage.removeItem(storageKey("reelmind.pending-inquiry"));
  const controller = new AbortController();
  cancel.addEventListener("click", () => controller.abort());
  window.addEventListener("pagehide", () => controller.abort(), { once: true });
  let receivedAnswer = false;
  try {
    const answer = await api("/api/ask", { prompt: pending.prompt, context: pending.context }, controller.signal);
    receivedAnswer = true;
    if (answer.kind === "posts") {
      captureRetrieved(answer.items);
      writeSession("reelmind.observatory-query", {
        prompt: pending.prompt,
        title: answer.title,
        summary: answer.summary,
        filters: answer.filters || pending.context,
        total: answer.total ?? answer.items?.length ?? 0,
        next_offset: answer.next_offset ?? null,
      });
    }
    const inquiry = { prompt: pending.prompt, summary: answer.summary, created_at: Math.floor(Date.now() / 1000) };
    const history = readSession("reelmind.inquiries", []);
    writeSession("reelmind.inquiries", [inquiry, ...history].slice(0, 20));
    if (!writeSession("reelmind.answer", { prompt: pending.prompt, answer, context: answer.filters || pending.context })) {
      throw new Error("This browser could not retain the result for the next page.");
    }
    if (answer.kind === "posts" && answer.items?.length) {
      location.replace("/observatory");
    } else {
      location.replace("/search");
    }
  } catch (error) {
    if (error.name === "AbortError") return;
    indicator.hidden = true;
    title.textContent = "Could not complete the inquiry.";
    notice.textContent = error.message;
    if (!receivedAnswer) {
      notice.after(savedReelSearch({ ...pending, buttonLabel: "Try again" }));
    }
    cancel.textContent = "Return to Curiosity";
  }
}

function sourceRows(list, sources) {
  for (const reel of sources) {
    const detail = el("div");
    detail.hidden = true;
    detail.append(el("p", "excerpt", reel.caption || "This export has no caption for the saved post."));
    const external = original(reel.url);
    if (external) detail.append(external);
    const reveal = row({
      title: reel.caption || "Instagram post",
      detail: reel.collections?.join(" · ") || "",
      indicator: "View source",
      onSelect: () => {
        detail.hidden = !detail.hidden;
        reveal.setAttribute("aria-expanded", String(!detail.hidden));
      },
    });
    reveal.setAttribute("aria-expanded", "false");
    list.append(reveal, detail);
  }
}

async function searchResult() {
  const result = readSession("reelmind.answer");
  setAskContext({
    key: "search",
    label: result?.context ? "Search results" : "Entire library",
    scope: "homepage",
    filters: result?.context,
    placeholder: result?.context ? "Ask a follow-up about these results…" : "Ask about your saved reels…",
    suggestion: result?.context ? "Build a learning roadmap from these reels" : "What did I save about AI agents?",
  });
  if (!result) {
    page.append(heading("", "Search."), savedReelSearch());
    return;
  }
  const { answer, prompt } = result;
  page.append(heading("", answer.title, prompt), el("p", "excerpt", answer.summary));
  if (answer.kind === "posts" && !answer.items.length) {
    page.append(savedReelSearch({ prompt, context: answer.filters || result.context }));
    return;
  }
  const sources = [];
  if (answer.kind === "posts" && answer.items.length) {
    page.append(el("h2", "section-title", "Source evidence."));
    const list = el("div");
    sourceRows(list, answer.items);
    sources.push(...answer.items.map((item) => item.url));
    page.append(list);
    let offset = answer.next_offset;
    const more = action("Load more sources", async () => {
      more.disabled = true;
      const note = status();
      initBackButton();
try {
        const params = new URLSearchParams({ ...answer.filters, offset });
        const next = await api("/api/posts?" + params);
        sourceRows(list, next.items);
        captureRetrieved(next.items, true);
        offset = next.next_offset;
        more.hidden = offset === null;
      } catch (error) { note.textContent = error.message; more.after(note); }
      finally { more.disabled = false; }
    }, "action more");
    more.hidden = offset === null;
    page.append(more);
  } else if (answer.kind === "roadmap") {
    const steps = el("ol", "result-steps");
    for (const step of answer.steps) {
      const item = el("li");
      item.append(el("h3", "", step.title), el("p", "excerpt", step.practice));
      if (step.source.excerpt) item.append(el("blockquote", "excerpt", step.source.excerpt));
      const external = original(step.source.url);
      if (external) { item.append(external); sources.push(step.source.url); }
      steps.append(item);
    }
    page.append(steps);
  } else if (answer.kind === "collections") {
    const list = el("ul", "excerpt");
    for (const collection of answer.items) list.append(el("li", "", collection.name || "Unnamed collection"));
    page.append(list);
  }
  const controls = el("div", "list-tools");
  const note = status();
  const { keepDiscovery } = await import("./study-evidence.js");
  const body = answer.kind === "roadmap"
    ? [prompt, answer.summary, ...answer.steps.map((step) => `${step.title}\n${step.practice}`)].join("\n\n")
    : prompt + "\n\n" + answer.summary;
  controls.append(keepDiscovery(answer.title, body, sources, note));
  page.append(controls, note);

}

const routes = {
  "/archive": ["./study-archive.js", "archive"],
  "/archive/collections": ["./study-archive.js", "collections"],
  "/archive/collection": ["./study-archive.js", "collection"],
  "/archive/post": ["./study-archive.js", "post"],
  "/observatory": ["./study-evidence.js", "observatory"],
  "/ideas": ["./study-ideas.js", "ideas"],
};
initBackButton();
try {
  if (location.pathname === "/workspace") {
    location.replace(query.get("view") === "collections" ? "/archive/collections" : "/archive");
  } else if (location.pathname === "/search/progress") {
    await searchProgress();
  } else if (location.pathname === "/search") {
    await searchResult();
  } else {
    const [module, method] = routes[location.pathname];
    const implementation = await import(module);
    await implementation[method]();
  }
} catch (error) {
  page.replaceChildren(status(error.message || "This page could not be opened."));
}

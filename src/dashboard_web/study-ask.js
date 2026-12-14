import { api, el, link, original, readSession, stamp, writeSession } from "./study-common.js";
import { captureRetrieved } from "./study-prompt.js";

const THREADS_KEY = "reelmind.ask.threads";
const DRAFTS_KEY = "reelmind.ask.drafts";

let mounted = false;
let activeContext = {
  key: "homepage",
  label: "Entire library",
  scope: "homepage",
  placeholder: "Ask about your saved reels…",
  suggestion: "What did I save about AI agents?",
};

const threads = new Map(Object.entries(readSession(THREADS_KEY, {})));
const drafts = new Map(Object.entries(readSession(DRAFTS_KEY, {})));
const runs = new Map();

function persistThreads() {
  const entries = [...threads.entries()].slice(-20).map(([k, list]) => [
    k,
    list.filter((item) => item.answer !== null).slice(-20),
  ]);
  writeSession(THREADS_KEY, Object.fromEntries(entries));
}

function persistDrafts() {
  const entries = [...drafts.entries()].filter(([, v]) => v).slice(-20);
  writeSession(DRAFTS_KEY, Object.fromEntries(entries));
}

function syncViewport() {
  const height = window.visualViewport?.height || window.innerHeight;
  document.documentElement.style.setProperty("--ask-viewport", `${Math.round(height)}px`);
}

function elements() {
  return {
    root: document.getElementById("ask-root"),
    panel: document.getElementById("ask-panel"),
    dot: document.getElementById("ask-dot"),
    history: document.getElementById("ask-history"),
    form: document.getElementById("ask-form"),
    input: document.getElementById("ask-input"),
    send: document.getElementById("ask-send"),
  };
}

export function isAskOpen() {
  const { panel } = elements();
  return Boolean(panel && !panel.hidden);
}

function syncInputHeight() {
  const { input } = elements();
  if (!input) return;
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
}

export function toggleAsk(open) {
  ensureAskMounted();
  const { panel, dot, input } = elements();
  const next = typeof open === "boolean" ? open : panel.hidden;
  document.body.classList.toggle("ask-open", next);
  panel.hidden = !next;
  dot.setAttribute("aria-expanded", String(next));
  if (next) {
    renderChat();
    syncInputHeight();
    input.focus({ preventScroll: true });
  } else {
    dot.focus({ preventScroll: true });
  }
}

export function setAskContext(nextContext) {
  ensureAskMounted();
  const { input } = elements();
  if (activeContext?.key && input) {
    const currentDraft = input.value;
    if (currentDraft) drafts.set(activeContext.key, currentDraft);
    else drafts.delete(activeContext.key);
    persistDrafts();
  }
  activeContext = {
    key: "homepage",
    label: "Entire library",
    scope: "homepage",
    placeholder: "Ask about your saved reels…",
    suggestion: "What did I save about AI agents?",
    ...nextContext,
  };
  if (input) {
    input.value = drafts.get(activeContext.key) || "";
    syncInputHeight();
  }
  renderChat();
}

function formatBackendAnswer(scope, result) {
  if (scope === "observatory") {
    const lines = [result.summary];
    for (const item of (result.items || []).slice(0, 4)) {
      const time = item.at_s === null || item.at_s === undefined ? "" : ` (${stamp(item.at_s)})`;
      lines.push(`\n• ${item.kind}${time}: "${item.text}"`);
    }
    const sources = (result.items || []).map((item) => ({
      reel_id: item.reel_id,
      kind: item.kind,
      at_s: item.at_s,
    }));
    const checked = (result.items || []).length;
    const missing = (result.missing || []).length;
    const parts = [];
    if (checked) parts.push(`${checked} excerpt${checked === 1 ? "" : "s"}`);
    if (missing) parts.push(`${missing} reel${missing === 1 ? "" : "s"} need analysis`);
    return {
      text: lines.join(""),
      provenance: parts.join(" · ") || "Observatory evidence",
      sources,
    };
  }

  if (scope === "ideas") {
    const lines = [result.summary];
    if (result.highlights?.length) {
      for (const h of result.highlights.slice(0, 4)) lines.push(`\n• ${h.text}`);
    } else if (result.items?.length) {
      for (const item of result.items.slice(0, 3)) {
        const preview = (item.title ? `${item.title}: ` : "") + item.body.slice(0, 140);
        lines.push(`\n• ${preview}${item.body.length > 140 ? "…" : ""}`);
      }
    }
    return {
      text: lines.join(""),
      provenance: result.saved ? "Saved to Ideas" : `${(result.items || []).length} matching note(s)`,
      sources: [],
    };
  }

  if (result.kind === "roadmap") {
    const lines = [result.summary];
    for (const [idx, step] of (result.steps || []).entries()) {
      lines.push(`\n${idx + 1}. ${step.title} — ${step.practice}`);
    }
    return {
      text: lines.join(""),
      provenance: `${(result.steps || []).length} roadmap steps from saved captions`,
      sources: (result.steps || []).map((s) => ({ url: s.source?.url })).filter((s) => s.url),
      filters: result.filters,
    };
  }

  if (result.kind === "collections") {
    const lines = [result.summary];
    for (const col of (result.items || []).slice(0, 6)) {
      lines.push(`\n• ${col.name || "Unnamed collection"} (${col.reel_count ?? 0})`);
    }
    return { text: lines.join(""), provenance: "Collections catalog", sources: [] };
  }

  const items = result.items || [];
  const lines = [result.summary];
  for (const item of items.slice(0, 4)) {
    const label = item.caption ? item.caption.slice(0, 120) + (item.caption.length > 120 ? "…" : "") : item.reel_id;
    lines.push(`\n• ${label}`);
  }
  return {
    text: lines.join(""),
    provenance: `${result.total ?? items.length} matching reel(s)`,
    sources: items.map((item) => ({ reel_id: item.reel_id, url: item.url })),
    filters: result.filters,
    openObservatory: Boolean(items.length),
  };
}

function buildResearchSources(ctx) {
  if (ctx.scope === "observatory") {
    const list = ctx.items?.length
      ? ctx.items.map((item) => ({
        title: item.caption ? item.caption.slice(0, 56) : item.reel_id,
        status: ctx.reelIds?.length === 1 ? "Reading" : "Checking reel",
      }))
      : (ctx.reelIds || []).map((id) => ({ title: id, status: "Checking reel" }));
    return list.slice(0, 20);
  }
  if (ctx.scope === "ideas") {
    return [{ title: "Personal notes & saved discoveries", status: "Searching" }];
  }
  if (ctx.scope === "archive" && ctx.collectionId) {
    return [{ title: ctx.label || "Active collection", status: "Searching collection" }];
  }
  return [{ title: ctx.label || "Saved library", status: "Searching library" }];
}

function appendInlineMarkdown(parent, text) {
  const pattern = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g;
  let lastIndex = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > lastIndex) {
      parent.append(document.createTextNode(text.slice(lastIndex, match.index)));
    }
    const token = match[0];
    if (token.startsWith("**")) {
      const node = el("strong", "", token.slice(2, -2));
      parent.append(node);
    } else if (token.startsWith("*")) {
      const node = el("em", "", token.slice(1, -1));
      parent.append(node);
    } else {
      const node = el("code", "", token.slice(1, -1));
      parent.append(node);
    }
    lastIndex = match.index + token.length;
  }
  if (lastIndex < text.length) {
    parent.append(document.createTextNode(text.slice(lastIndex)));
  }
}

function parseTableCells(line) {
  return line.replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
}

function isTableSeparator(line) {
  return /^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$/.test(line);
}

export function renderMarkdown(container, text) {
  const lines = String(text || "").replace(/\r\n?/g, "\n").split("\n");
  let listNode = null;
  let listTag = null;

  function flushList() {
    if (listNode) {
      container.append(listNode);
      listNode = null;
      listTag = null;
    }
  }

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i].trim();
    if (!line) {
      flushList();
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1].trim())) {
      flushList();
      const wrap = el("div", "md-table-wrap");
      const table = el("table", "md-table");
      const thead = el("thead");
      const headRow = el("tr");
      for (const cellText of parseTableCells(line)) {
        const th = el("th");
        appendInlineMarkdown(th, cellText);
        headRow.append(th);
      }
      thead.append(headRow);
      table.append(thead);

      const tbody = el("tbody");
      i += 2;
      while (i < lines.length && lines[i].trim().includes("|")) {
        const rowLine = lines[i].trim();
        if (!rowLine) break;
        const tr = el("tr");
        for (const cellText of parseTableCells(rowLine)) {
          const td = el("td");
          appendInlineMarkdown(td, cellText);
          tr.append(td);
        }
        tbody.append(tr);
        i += 1;
      }
      i -= 1;
      table.append(tbody);
      wrap.append(table);
      container.append(wrap);
      continue;
    }
    const heading = /^#{1,4}\s+(.+)$/.exec(line);
    if (heading) {
      flushList();
      const h = el("p", "md-heading");
      appendInlineMarkdown(h, heading[1]);
      container.append(h);
      continue;
    }
    const ul = /^(?:[-*•])\s+(.+)$/.exec(line);
    if (ul) {
      if (listTag !== "ul") {
        flushList();
        listTag = "ul";
        listNode = el("ul");
      }
      const li = el("li");
      appendInlineMarkdown(li, ul[1]);
      listNode.append(li);
      continue;
    }
    const ol = /^\d+[.)]\s+(.+)$/.exec(line);
    if (ol) {
      if (listTag !== "ol") {
        flushList();
        listTag = "ol";
        listNode = el("ol");
      }
      const li = el("li");
      appendInlineMarkdown(li, ol[1]);
      listNode.append(li);
      continue;
    }
    flushList();
    const p = el("p");
    appendInlineMarkdown(p, line);
    container.append(p);
  }
  flushList();
}

export function renderAnswer(container, answer, evidence = {}) {
  function friendlyKind(kind) {
    const low = String(kind || "").toLowerCase();
    if (low === "ocr") return "On-screen text";
    if (low === "transcript" || low === "speech") return "Spoken";
    if (low === "caption") return "Caption";
    return "From reel";
  }
  function cite(source) {
    const quote = el("blockquote", "recall-quote", source.text);
    quote.append(el("small", "", friendlyKind(source.kind)));
    container.append(quote);
  }
  if (evidence.claims?.length) {
    for (const claim of evidence.claims) {
      renderMarkdown(container, claim.text);
      cite(claim.source);
    }
  } else {
    renderMarkdown(container, answer);
    for (const source of evidence.excerpts || []) cite(source);
  }
}

function renderChat() {
  const { history, input, send } = elements();
  if (!history) return;
  const k = activeContext.key;
  const thread = threads.get(k) || [];
  const activeRun = runs.get(k);

  input.placeholder = activeContext.placeholder || "Ask about your reels…";
  send.disabled = Boolean(activeRun);
  history.replaceChildren();

  for (const turn of thread) {
    history.append(el("div", "question", turn.q));
    if (turn.answer !== null) {
      const answerNode = el("div", "answer");
      renderAnswer(answerNode, turn.answer, turn);
      if (turn.openObservatory && activeContext.scope !== "observatory") {
        answerNode.append(link("Open in Observatory ↗", "/observatory", "ask-source-link"));
      } else if (turn.sources?.length) {
        const firstUrl = turn.sources.find((s) => s.url)?.url;
        const linkNode = firstUrl ? original(firstUrl) : null;
        if (linkNode) {
          linkNode.classList.add("ask-source-link");
          answerNode.append(linkNode);
        }
      }
      history.append(answerNode);
    } else {
      const activity = el("button", "research");
      activity.type = "button";
      activity.setAttribute("aria-expanded", String(Boolean(turn.expanded)));
      activity.append(
        el("span", "pulse"),
        el("span", "", turn.activityLabel || "Searching…"),
        el("span", "", turn.expanded ? "⌃" : "⌄"),
      );
      activity.addEventListener("click", () => {
        turn.expanded = !turn.expanded;
        renderChat();
      });
      history.append(activity);
      if (turn.stopWait) {
        const stopBtn = el("button", "ask-source-link", "Stop waiting");
        stopBtn.type = "button";
        stopBtn.addEventListener("click", () => turn.stopWait());
        history.append(stopBtn);
      }
      if (turn.expanded && turn.researchSources?.length) {
        const list = el("div", "research-list");
        for (const src of turn.researchSources) {
          list.append(el("div", "", `${src.title} · ${src.status}`));
        }
        history.append(list);
      }
    }
  }
  history.scrollTop = history.scrollHeight;
}

async function submitQuestion(event) {
  event.preventDefault();
  const { input } = elements();
  const ctx = { ...activeContext };
  const k = ctx.key;
  const q = input.value.trim();
  if (!q || runs.has(k)) return;

  const thread = threads.get(k) || [];
  const historyPayload = thread
    .filter((item) => item.answer !== null && !item.error)
    .slice(-6)
    .map((item) => ({ q: item.q, a: item.answer.slice(0, 1200) }));

  const researchSources = buildResearchSources(ctx);
  const count = ctx.reelIds?.length || 0;
  const activityLabel = ctx.scope === "observatory"
    ? (count === 1 ? "Reading selected reel…" : `Searching ${count} reels…`)
    : ctx.scope === "ideas"
      ? "Searching your notes…"
      : `Searching ${ctx.label.toLowerCase()}…`;

  const turn = {
    q,
    activityLabel,
    researchSources,
    expanded: false,
    answer: null,
    provenance: null,
    sources: [],
    error: false,
  };
  thread.push(turn);
  threads.set(k, thread);

  input.value = "";
  syncInputHeight();
  drafts.delete(k);
  persistDrafts();

  const controller = new AbortController();
  runs.set(k, controller);
  renderChat();

  try {
    if (ctx.scope === "observatory" && !ctx.reelIds?.length) {
      throw new Error("Search your archive first to bring reels into Observatory.");
    }
    const payload = {
      scope: ctx.scope,
      prompt: q,
      history: historyPayload,
    };
    if (ctx.reelIds?.length) payload.reel_ids = ctx.reelIds;
    if (ctx.collectionId) payload.collection_id = Number(ctx.collectionId);
    if (ctx.filters) payload.filters = ctx.filters;
    if (ctx.curated) payload.curated = true;

    const response = await api("/api/agent", payload, controller.signal);

    if (response.mode === "batch_analysis") {
      window.dispatchEvent(new Event("reelmind-batch"));
      let status = response;
      let stoppedEarly = false;
      turn.stopWait = () => {
        stoppedEarly = true;
        controller.abort();
      };
      const formatBatchStatus = (s) => `Preparing ${s.total} reels… (${s.ready || 0} ready)`;
      while (status.pending > 0 && !stoppedEarly) {
        turn.activityLabel = formatBatchStatus(status);
        renderChat();
        try {
          await new Promise((resolve, reject) => {
            const timer = setTimeout(resolve, 1500);
            controller.signal.addEventListener("abort", () => {
              clearTimeout(timer);
              reject(new DOMException("Aborted", "AbortError"));
            }, { once: true });
          });
          status = await api("/api/analyze/batch", { reel_ids: response.reel_ids, start: false }, controller.signal);
        } catch (err) {
          if (err.name === "AbortError" && stoppedEarly) break;
          throw err;
        }
      }
      turn.stopWait = null;
      if (stoppedEarly) {
        turn.answer = `Stopped waiting (${status.ready || 0} of ${status.total} reels ready so far). You can ask your question now while the rest finish in the background.`;
      } else if (status.paused) {
        turn.answer = status.ready + " ready. Resume analysis in Observatory when you want to continue.";
      } else if ((status.failed || 0) > 0) {
        turn.answer = `${status.ready || 0} of ${status.total} reels are ready (${status.failed} could not be read). Ask your question whenever you're ready.`;
      } else {
        turn.answer = `All ${status.total} reels are ready. Ask your question whenever you're ready.`;
      }
    } else if (response.mode === "agent") {
      turn.answer = response.answer;
      turn.claims = response.claims;
      turn.excerpts = response.excerpts;
      turn.sources = response.sources || [];
      const missingCount = (response.missing || []).length;
      turn.provenance = missingCount
        ? `${missingCount} reel${missingCount === 1 ? "" : "s"} need analysis`
        : response.status === "cited" ? "From your saved reels" : "Insufficient evidence";
      turn.openObservatory = Boolean(turn.sources.length && ctx.scope !== "observatory");
      if (turn.sources.length && ctx.scope !== "observatory") {
        captureRetrieved(turn.sources, false);
      }
      if (typeof ctx.onResult === "function") ctx.onResult(response);
    } else {
      const result = response.result;
      if (ctx.scope === "archive" && result.items?.length) {
        captureRetrieved(result.items, false);
        writeSession("reelmind.observatory-query", {
          prompt: q,
          title: result.title,
          summary: result.summary,
          filters: result.filters || (ctx.collectionId ? { collection_id: Number(ctx.collectionId) } : {}),
          total: result.total ?? result.items.length,
          next_offset: result.next_offset ?? null,
        });
      } else if (ctx.scope === "homepage" && result.kind === "posts" && result.items?.length) {
        captureRetrieved(result.items, Boolean(ctx.filters));
        writeSession("reelmind.observatory-query", {
          prompt: q,
          title: result.title,
          summary: result.summary,
          filters: result.filters || ctx.filters,
          total: result.total ?? result.items.length,
          next_offset: result.next_offset ?? null,
        });
      }

      const formatted = formatBackendAnswer(ctx.scope, result);
      turn.answer = formatted.text;
      turn.provenance = response.missing_api_key
        ? "From your saved reels"
        : formatted.provenance;
      turn.sources = formatted.sources;
      turn.openObservatory = Boolean(formatted.openObservatory);
      if (formatted.filters && activeContext.key === k) {
        activeContext.filters = formatted.filters;
      }
      if (typeof ctx.onResult === "function") ctx.onResult(result);
    }
  } catch (error) {
    turn.stopWait = null;
    if (error.name === "AbortError") return;
    turn.answer = error.message || "ReelMind could not complete that request.";
    turn.provenance = "Request failed";
    turn.error = true;
  } finally {
    runs.delete(k);
    persistThreads();
    if (activeContext.key === k) renderChat();
  }
}

export function ensureAskMounted() {
  if (mounted) return;
  mounted = true;

  const wrapper = el("div", "ask");
  wrapper.id = "ask-root";
  wrapper.innerHTML = `
    <section class="panel" id="ask-panel" hidden aria-label="Ask Me conversation">
      <div class="history" id="ask-history" aria-live="polite"></div>
      <form class="compose" id="ask-form">
        <textarea id="ask-input" rows="1" maxlength="512" placeholder="Ask about your reels…" aria-label="Ask Me question" required></textarea>
        <button type="submit" class="send" id="ask-send" aria-label="Send">↑</button>
      </form>
    </section>
    <button type="button" class="dot" id="ask-dot" aria-label="Open Ask Me" aria-expanded="false">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
        <path d="M12 2c0 6-4 10-10 10 6 0 10 4 10 10 0-6 4-10 10-10-6 0-10-4-10-10Z"/>
        <circle cx="12" cy="12" r="2"/>
      </svg>
    </button>`;
  document.body.append(wrapper);

  syncViewport();
  window.addEventListener("resize", syncViewport);
  window.visualViewport?.addEventListener("resize", syncViewport);

  const { dot, form, input } = elements();
  dot.addEventListener("click", () => toggleAsk());
  form.addEventListener("submit", submitQuestion);
  input.addEventListener("input", () => {
    syncInputHeight();
    const val = input.value;
    if (val) drafts.set(activeContext.key, val);
    else drafts.delete(activeContext.key);
    persistDrafts();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  document.addEventListener("keydown", (event) => {
    const openDialog = document.querySelector("dialog[open]");
    if (event.key === "Escape" && isAskOpen() && !openDialog) {
      toggleAsk(false);
    }
  });

  renderChat();
}

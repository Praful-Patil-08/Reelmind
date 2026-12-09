"use strict";

const $ = (id) => document.getElementById(id);
const count = new Intl.NumberFormat();
const formatDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
const state = { view: "ask", history: [], context: null, collection: null, origin: "all", version: 0, sending: false };
let noticeTimer;
let pendingAsk;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", `/assets/icons.svg#${name}`);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

function button(text, className, onClick) {
  const node = element("button", className, text);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

async function api(path, body, signal) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const response = await fetch(path, { ...options, signal });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The dashboard request failed.");
  return data;
}

function notice(text) {
  clearTimeout(noticeTimer);
  $("notice").textContent = text;
  $("notice").hidden = false;
  noticeTimer = setTimeout(() => { $("notice").hidden = true; }, 4500);
}

function skeleton(target) {
  target.setAttribute("aria-busy", "true");
  target.replaceChildren(element("div", "skeleton"), element("div", "skeleton"));
}

function postRow(post) {
  const row = element("article", "post-row");
  const symbol = element("span", "post-symbol");
  symbol.append(icon("movie"));
  const main = element("div", "post-main");
  const caption = element("p", post.caption ? "post-caption" : "post-caption empty-caption", post.caption || "Caption unavailable in the export.");
  const meta = element("div", "post-meta");
  if (post.saved_timestamp !== null) {
    const date = new Date(post.saved_timestamp * 1000);
    if (Number.isFinite(date.getTime())) meta.append(element("span", "", formatDate.format(date)));
  }
  if (post.collections.length) meta.append(element("span", "", post.collections.slice(0, 2).join(" / ")));
  if (!meta.childElementCount) meta.append(element("span", "", post.reel_id));
  if (post.match_reason) meta.append(element("span", "post-match", post.match_reason));
  main.append(caption, meta);
  const actions = element("div", "post-actions");
  const manage = button("", "icon-button", () => openMembership(post));
  manage.setAttribute("aria-label", `Manage collections for ${post.reel_id}`);
  manage.title = "Manage collections";
  manage.append(icon("folder-plus"));
  const original = element("a", "button open-post", "Open in Instagram");
  original.href = post.url;
  original.target = "_blank";
  original.rel = "noopener noreferrer";
  original.append(icon("external-link"));
  actions.append(manage, original);
  row.append(symbol, main, actions);
  return row;
}

function collectionLink(collection, card = false) {
  const name = collection.name || "Unnamed collection";
  const link = button("", card ? "collection-link collection-card" : "collection-link", () => setView("posts", collection));
  const label = element("span", "", name);
  if (card) label.append(element("span", "", collection.origin === "personal" ? "Personal" : "Imported"));
  link.append(icon("folders"), label, element("span", "count", count.format(collection.reel_count)));
  return link;
}

function showPosts(target, posts, { append = false, recent = false } = {}) {
  if (!append) target.replaceChildren();
  target.setAttribute("aria-busy", "false");
  target.classList.toggle("recent", recent);
  if (!posts.length && !append) target.append(element("p", "empty", "No matching saved posts."));
  else target.append(...posts.map(postRow));
}

async function refreshOverview() {
  const overview = await api("/api/state");
  $("total-posts").textContent = count.format(overview.posts);
  $("total-collections").textContent = count.format(overview.collections);
  $("total-captions").textContent = count.format(overview.captions);
  const sources = overview.export_files;
  $("source-description").textContent = sources ? `${sources} Instagram export ${sources === 1 ? "file" : "files"}` : "Instagram exports";
  $("top-collections").replaceChildren(...overview.top_collections.map((collection) => collectionLink(collection)));
  showPosts($("recent-posts"), overview.recent, { recent: true });
  if (!overview.posts) $("recent-posts").replaceChildren(element("p", "empty", "Add an Instagram JSON export to your source folder, then refresh exports."));
  if (overview.import_problem) notice(overview.import_problem);
}

function toggleMenu(open) {
  $("sidebar").classList.toggle("open", open);
  $("menu").setAttribute("aria-expanded", String(open));
  $("scrim").hidden = !open;
}

function setConversation(prompt) {
  $("welcome").hidden = true;
  $("conversation").hidden = false;
  $("suggestions").hidden = true;
  $("latest").hidden = true;
  $("question").textContent = prompt;
}

function setView(view, collection = null) {
  state.view = view;
  state.collection = collection;
  state.version += 1;
  toggleMenu(false);
  for (const node of document.querySelectorAll(".navigation")) {
    if (node.dataset.view === view) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  }
  $("ask-view").hidden = view !== "ask";
  $("library-view").hidden = view === "ask";
  $("breadcrumb-view").textContent = { ask: "Ask ReelMind", posts: "Saved posts", collections: "Collections" }[view];
  if (view === "ask") {
    state.context = null;
    $("welcome").hidden = false;
    $("conversation").hidden = true;
    $("suggestions").hidden = false;
    $("latest").hidden = false;
    $("prompt").value = "";
    $("prompt").focus();
  } else {
    loadLibrary();
  }
  window.scrollTo(0, 0);
}

function pagePosts(filters, offset) {
  return api(`/api/posts?${new URLSearchParams({ ...filters, offset })}`);
}

function morePosts(target, list, data, filters, version) {
  if (data.next_offset === null) return;
  const more = button("Load more", "button secondary more", async () => {
    more.disabled = true;
    try {
      const page = await pagePosts(filters, data.next_offset);
      if (version !== state.version) return;
      showPosts(list, page.items, { append: true });
      more.remove();
      morePosts(target, list, page, filters, version);
    } catch (error) {
      notice(error.message);
    } finally {
      more.disabled = false;
    }
  });
  target.append(more);
}

async function loadLibrary() {
  const version = ++state.version;
  const target = $("library-items");
  const collections = state.view === "collections";
  $("library-title").textContent = collections ? "Collections" : state.collection?.name || "Saved posts";
  $("library-summary").textContent = "";
  $("create-collection").hidden = !collections;
  $("library-tabs").hidden = !collections;
  skeleton(target);
  try {
    if (collections) {
      const grid = element("div", "collection-grid");
      async function page(cursor, oldButton) {
        const data = await api(`/api/collections?${new URLSearchParams({ cursor, origin: state.origin })}`);
        if (version !== state.version) return;
        if (!oldButton) {
          $("library-summary").textContent = "Browse imported collections or organize posts in your own.";
          target.replaceChildren(grid);
          target.setAttribute("aria-busy", "false");
          if (!data.items.length) target.append(element("p", "empty", "No collections in this view yet."));
        } else oldButton.remove();
        grid.append(...data.items.map((item) => collectionLink(item, true)));
        if (data.next_cursor !== null) {
          const next = button("Load more", "button secondary more", async () => {
            next.disabled = true;
            try { await page(data.next_cursor, next); } catch (error) { notice(error.message); next.disabled = false; }
          });
          target.append(next);
        }
      }
      await page(0);
    } else {
      const filters = state.collection ? { collection_id: state.collection.collection_id } : {};
      const data = await pagePosts(filters, 0);
      if (version !== state.version) return;
      $("library-summary").textContent = `${count.format(data.total)} saved ${data.total === 1 ? "post" : "posts"}`;
      const list = element("div", "post-list");
      target.replaceChildren(list);
      target.setAttribute("aria-busy", "false");
      showPosts(list, data.items);
      morePosts(target, list, data, filters, version);
    }
  } catch (error) {
    if (version === state.version) {
      target.setAttribute("aria-busy", "false");
      target.replaceChildren(element("p", "error", error.message));
    }
  }
}

function renderAnswer(data) {
  const target = $("answer");
  target.setAttribute("aria-busy", "false");
  const heading = element("div", "answer-heading");
  heading.append(icon("sparkles"), element("h2", "", data.title));
  target.replaceChildren(heading, element("p", "answer-summary", data.summary));
  if (data.kind === "posts") {
    if (data.total && data.search) {
      target.append(button("Build a learning roadmap", "button secondary roadmap-action",
        () => ask("Build a learning roadmap based on these reels.")));
    }
    const list = element("div", "post-list");
    target.append(list);
    showPosts(list, data.items);
    morePosts(target, list, data, data.filters, state.version);
  } else if (data.kind === "collections") {
    const grid = element("div", "collection-grid");
    grid.append(...data.items.map((item) => collectionLink(item, true)));
    target.append(grid);
  } else if (data.kind === "roadmap") {
    const list = element("ol", "roadmap");
    for (const step of data.steps) {
      const item = element("li", "roadmap-step");
      const link = element("a", "text-button roadmap-link", "Open supporting reel");
      link.href = step.source.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.append(icon("external-link"));
      item.append(element("h3", "", step.title), element("p", "roadmap-task", step.practice),
        element("blockquote", "roadmap-evidence", step.source.excerpt), link);
      list.append(item);
    }
    target.append(list);
  }
}

function saveHistory(prompt, answer, context) {
  state.history.unshift({ prompt, answer, context });
  state.history = state.history.slice(0, 8);
  $("history").hidden = false;
  $("history-items").replaceChildren(...state.history.map((entry) => {
    const history = button("", "history-link", () => {
      setView("ask");
      state.context = entry.context;
      setConversation(entry.prompt);
      renderAnswer(entry.answer);
    });
    history.append(icon("message-circle"), element("span", "", entry.prompt));
    return history;
  }));
}

async function ask(prompt) {
  if (!prompt.trim() || state.sending) return;
  const version = ++state.version;
  const previousContext = state.context;
  const controller = new AbortController();
  pendingAsk = controller;
  state.sending = true;
  $("send").disabled = true;
  $("cancel-search").hidden = false;
  setConversation(prompt);
  skeleton($("answer"));
  $("prompt").value = "";
  window.scrollTo(0, 0);
  try {
    const answer = await api("/api/ask", { prompt, context: previousContext }, controller.signal);
    const hasSearchContext = (answer.kind === "posts" && answer.total > 0) || answer.kind === "roadmap";
    const context = hasSearchContext ? answer.filters : previousContext;
    saveHistory(prompt, answer, context);
    if (version === state.version) {
      state.context = context;
      renderAnswer(answer);
    }
    refreshOverview().catch((error) => notice(error.message));
  } catch (error) {
    if (version === state.version) {
      $("prompt").value = prompt;
      $("answer").setAttribute("aria-busy", "false");
      const cancelled = error.name === "AbortError";
      $("answer").replaceChildren(element("p", cancelled ? "empty" : "error",
        cancelled ? "Stopped waiting for the response." : error.message));
      if (cancelled) $("prompt").focus();
    }
  } finally {
    state.sending = false;
    pendingAsk = null;
    $("send").disabled = false;
    $("cancel-search").hidden = true;
  }
}

function beginDialog(title) {
  $("dialog-title").textContent = title;
  $("dialog-error").hidden = true;
  const form = $("edit-form");
  form.replaceChildren();
  form.onsubmit = null;
  if (!$("edit-dialog").open) $("edit-dialog").showModal();
  return form;
}

function formField(form, field, labelText) {
  field.id = "dialog-field";
  const label = element("label", "", labelText);
  label.htmlFor = field.id;
  form.append(label, field);
  field.focus();
}

function dialogSubmit(form, handler) {
  form.onsubmit = async (event) => {
    event.preventDefault();
    const submitter = event.submitter;
    if (submitter) submitter.disabled = true;
    try {
      const message = await handler(submitter);
      $("edit-dialog").close();
      notice(message);
      refreshOverview().catch((error) => notice(error.message));
      if (state.view !== "ask") loadLibrary();
    } catch (error) {
      $("dialog-error").textContent = error.message;
      $("dialog-error").hidden = false;
    } finally {
      if (submitter) submitter.disabled = false;
    }
  };
}

function openCreate() {
  const form = beginDialog("New personal collection");
  const name = element("input");
  name.required = true;
  name.maxLength = 120;
  formField(form, name, "Collection name");
  const action = element("div", "dialog-actions");
  action.append(element("button", "button primary", "Create collection"));
  form.append(action);
  dialogSubmit(form, async () => {
    const answer = await api("/api/ask", { prompt: `Create a collection called “${name.value}”` });
    return answer.summary;
  });
}

async function openMembership(post) {
  const form = beginDialog("Manage collections");
  form.append(element("p", "empty", "Loading personal collections…"));
  try {
    const collections = [];
    let cursor = 0;
    while (cursor !== null) {
      const page = await api(`/api/collections?origin=personal&cursor=${cursor}`);
      collections.push(...page.items);
      cursor = page.next_cursor;
    }
    if (!$("edit-dialog").open || $("dialog-title").textContent !== "Manage collections") return;
    form.replaceChildren();
    if (!collections.length) {
      form.append(element("p", "empty", "Create a personal collection for this post first."),
        button("New collection", "button primary", openCreate));
      return;
    }
    const choices = element("select");
    for (const collection of collections) {
      const option = element("option", "", collection.name);
      option.value = collection.collection_id;
      choices.append(option);
    }
    formField(form, choices, "Personal collection");
    const actions = element("div", "dialog-actions");
    const remove = element("button", "button secondary", "Remove from collection");
    remove.value = "remove";
    actions.append(remove, element("button", "button primary", "Add to collection"));
    form.append(actions);
    dialogSubmit(form, async (submitter) => {
      const result = await api("/api/membership", {
        collection_id: Number(choices.value), reel_id: post.reel_id, add: submitter?.value !== "remove",
      });
      return result.in_collection ? "The post is in the personal collection." : "The post is outside the personal collection.";
    });
  } catch (error) {
    form.replaceChildren(element("p", "error", error.message));
  }
}

document.addEventListener("click", (event) => {
  const view = event.target.closest("[data-view]");
  if (view) setView(view.dataset.view);
  const suggestion = event.target.closest("[data-prompt]");
  if (suggestion) ask(suggestion.dataset.prompt);
  const origin = event.target.closest("[data-origin]");
  if (origin) {
    state.origin = origin.dataset.origin;
    for (const tab of $("library-tabs").querySelectorAll("button")) tab.setAttribute("aria-pressed", String(tab === origin));
    loadLibrary();
  }
});
$("ask-form").addEventListener("submit", (event) => { event.preventDefault(); ask($("prompt").value); });
$("cancel-search").addEventListener("click", () => pendingAsk?.abort());
$("prompt").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); ask($("prompt").value); }
});
document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k" && !$("edit-dialog").open) {
    event.preventDefault();
    if (state.view !== "ask") setView("ask");
    else $("prompt").focus();
  }
  if (event.key === "Escape") toggleMenu(false);
});
$("menu").addEventListener("click", () => toggleMenu(!$("sidebar").classList.contains("open")));
$("scrim").addEventListener("click", () => toggleMenu(false));
$("create-collection").addEventListener("click", openCreate);
$("close-dialog").addEventListener("click", () => $("edit-dialog").close());
$("import").addEventListener("click", async () => {
  $("import").disabled = true;
  try {
    const result = await api("/api/import", {});
    notice(`${count.format(result.library_total)} posts in your library. ${count.format(result.new_posts)} added.`);
    await refreshOverview();
    if (state.view !== "ask") loadLibrary();
  } catch (error) {
    notice(error.message);
  } finally {
    $("import").disabled = false;
  }
});
skeleton($("recent-posts"));
refreshOverview().catch((error) => {
  $("recent-posts").setAttribute("aria-busy", "false");
  $("recent-posts").replaceChildren(element("p", "error", error.message));
});

const requestedView = new URLSearchParams(location.search).get("view");
if (requestedView === "posts" || requestedView === "collections") {
  setView(requestedView);
} else {
  let homePrompt;
  try {
    homePrompt = sessionStorage.getItem("reelmind.home-prompt");
    sessionStorage.removeItem("reelmind.home-prompt");
  } catch {
    // The workspace also works when browser storage is unavailable.
  }
  if (homePrompt) ask(homePrompt);
}

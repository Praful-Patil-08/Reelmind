import { action, api, el, filterBar, heading, link, number, original, page, query, readSession, reelRow, row, status } from "./study-common.js";
import { captureRetrieved, mountPrompt, scopedPrompt } from "./study-prompt.js";

function archiveTabs(active) {
  const nav = el("nav", "subnav");
  nav.setAttribute("aria-label", "Archive");
  for (const [label, href] of [["Saved posts", "/archive"], ["Collections", "/archive/collections"]]) {
    const item = link(label, href);
    if (label === active) item.setAttribute("aria-current", "page");
    nav.append(item);
  }
  return nav;
}

function searchField(label, placeholder) {
  const field = el("input");
  field.type = "search";
  field.maxLength = 512;
  field.placeholder = placeholder;
  field.setAttribute("aria-label", label);
  return field;
}

function postPages(target, filters, readFilter, collection) {
  let version = 0;
  return async function refresh(firstResult) {
    const id = ++version;
    const mode = readFilter();
    target.replaceChildren(status("Loading saved posts…"));
    if (mode === "observed") {
      target.replaceChildren(status("The archive needs a connected analysis index to filter observed reels."));
      return;
    }
    if (mode === "unobserved") {
      target.replaceChildren(status("An analysis index is needed to distinguish unobserved reels from unknown status."));
      return;
    }
    if (mode === "retrieved") {
      const term = filters().query?.toLocaleLowerCase() || "";
      const retrieved = readSession("reelmind.retrieved", []);
      const visible = retrieved.filter((reel) =>
        [reel.caption, reel.reel_id, ...reel.collections].some((text) => text?.toLocaleLowerCase().includes(term)));
      target.replaceChildren(...visible.map((reel) => reelRow(reel, "Retrieved", collection)));
      if (!visible.length) target.append(status("Run a search from Curiosity to retrieve reels."));
      return;
    }

    const selected = filters();
    async function append(offset, button) {
      try {
        const params = new URLSearchParams({ ...selected, offset });
        const result = !button && firstResult ? firstResult : await api("/api/posts?" + params);
        if (id !== version) return;
        if (button) button.remove();
        else target.replaceChildren();
        target.append(...result.items.map((reel) => reelRow(reel, "", collection)));
        if (firstResult) captureRetrieved(result.items, Boolean(button));
        if (!button && !result.items.length) target.append(status("No matching saved posts."));
        if (result.next_offset !== null) {
          const more = action("Load more", () => {
            more.disabled = true;
            append(result.next_offset, more);
          }, "action more");
          target.append(more);
        }
      } catch (error) {
        if (id !== version) return;
        if (button) { button.disabled = false; target.append(status(error.message)); }
        else target.replaceChildren(status(error.message));
      }
    }
    await append(0);
  };
}

export function archive() {
  const title = heading("", "Archive.", "Everything worth keeping.");
  const totals = el("div", "inline-totals");
  const message = status();
  async function overview() {
    const data = await api("/api/state");
    totals.replaceChildren(...[["Saved posts", data.posts], ["Collections", data.collections],
      ["Captions", data.captions]].map(([label, value]) => {
      const item = el("div");
      item.append(el("b", "", number(value)), el("span", "", label));
      return item;
    }));
    if (data.import_problem) message.textContent = data.import_problem;
  }
  const reload = action("Refresh exports", async () => {
    reload.disabled = true;
    try {
      const report = await api("/api/import", {});
      message.textContent = `${number(report.new_posts)} new saved posts added.`;
      await Promise.all([overview(), refresh()]);
    } catch (error) { message.textContent = error.message; }
    finally { reload.disabled = false; }
  });
  title.append(reload);
  const list = el("div");
  list.setAttribute("aria-live", "polite");
  let mode = "all";
  let searchFilters = {};
  const searchMessage = status();
  const refresh = postPages(list, () => searchFilters, () => mode);
  const filters = filterBar([["all", "All reels"], ["observed", "Observed"], ["unobserved", "Unobserved"], ["retrieved", "Retrieved"]],
    (value) => { mode = value; searchFilters = {}; searchMessage.textContent = ""; refresh(); });
  mountPrompt({ label: "Archive", placeholder: "Search your saved reels…", submit: async (prompt) => {
    const result = await scopedPrompt("archive", prompt);
    mode = "all";
    for (const node of filters.children) node.setAttribute("aria-pressed", String(node === filters.firstElementChild));
    searchFilters = result.filters;
    searchMessage.textContent = result.summary;
    await refresh(result);
  } });
  page.append(title, totals, message, archiveTabs("Saved posts"), filters, searchMessage, list);
  overview().catch((error) => { message.textContent = error.message; });
  refresh();
}

async function collectionMetadata(origin) {
  let cursor = 0;
  const all = [];
  do {
    const batch = await api("/api/collections?" + new URLSearchParams({ cursor, origin }));
    all.push(...batch.items);
    cursor = batch.next_cursor;
  } while (cursor !== null);
  return all;
}

export function collections() {
  const title = heading("", "Collections.", "A place for everything you gather.");
  const list = el("div");
  const message = status();
  const create = el("form", "inline-form");
  const name = searchField("Collection name", "Collection name");
  name.type = "text";
  name.required = true;
  name.maxLength = 120;
  create.hidden = true;
  const submit = action("Create");
  submit.type = "submit";
  const add = action("New collection", () => { create.hidden = false; name.focus(); });
  create.append(name, submit, action("Cancel", () => { create.hidden = true; add.focus(); }));
  title.append(add);
  let term = "";
  let origin = "all";
  let version = 0;
  let items = [];
  function render() {
    const matching = items.filter((item) => (item.name || "").toLocaleLowerCase().includes(term));
    let visible = 20;
    function draw() {
      list.replaceChildren(...matching.slice(0, visible).map((item) => row({
        title: item.name || "Unnamed collection",
        detail: item.origin === "imported" ? "Imported collection" : "Personal collection",
        indicator: number(item.reel_count) + " posts",
        href: "/archive/collection?" + new URLSearchParams({ id: item.collection_id }), collection: true,
      })));
      if (!matching.length) list.append(status("No collections in this view."));
      if (visible < matching.length) list.append(action("Load more", () => { visible += 20; draw(); }, "action more"));
    }
    draw();
  }
  async function load() {
    const current = ++version;
    list.replaceChildren(status("Loading collections…"));
    try {
      const batch = await collectionMetadata(origin);
      if (current === version) { items = batch; render(); }
    } catch (error) { if (current === version) list.replaceChildren(status(error.message)); }
  }
  const filters = filterBar([["all", "All"], ["imported", "Imported"], ["personal", "Personal"]],
    (value) => { origin = value; load(); });
  create.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!name.value.trim()) return;
    submit.disabled = true;
    try {
      const response = await api("/api/ask", { prompt: `Create a collection called “${name.value.trim()}”` });
      message.textContent = response.summary;
      create.hidden = true;
      name.value = "";
      add.focus();
      await load();
    } catch (error) { message.textContent = error.message; }
    finally { submit.disabled = false; }
  });
  mountPrompt({ label: "Archive · Collections", placeholder: "Find a collection…", submit: (prompt) => {
    term = prompt.replace(/^(?:find|search for|show me)(?: the)?\s+/i, "").trim().toLocaleLowerCase();
    if (/^(?:all collections|list (?:my )?collections)$/.test(term)) term = "";
    render();
  } });
  page.append(title, archiveTabs("Collections"), create, message, filters, list);
  load();
}

export async function collection() {
  const id = query.get("id");
  const message = status("Loading collection…");
  const results = el("div");
  let searchFilters = { collection_id: id };
  const refresh = postPages(results, () => searchFilters, () => "all", id);
  mountPrompt({ label: "Archive · Collection", placeholder: "Find reels in this collection…", submit: async (prompt) => {
    const result = await scopedPrompt("archive", prompt, { collection_id: Number(id) });
    searchFilters = result.filters;
    await refresh(result);
  } });
  page.append(link("← Collections", "/archive/collections", "back"), message);
  try {
    const match = (await collectionMetadata("all")).find((item) => String(item.collection_id) === id);
    if (!match) throw new Error("This collection could not be found.");
    message.remove();
    page.append(heading("", match.name || "Unnamed collection", number(match.reel_count) + " saved posts"), results);
    refresh();
  } catch (error) { message.textContent = error.message; }
}

export async function post() {
  const id = query.get("id") || "";
  const collectionId = query.get("collection");
  const parent = /^\d+$/.test(collectionId) ? "/archive/collection?" + new URLSearchParams({ id: collectionId }) : "/archive";
  const message = status("Loading saved post…");
  const searchResults = el("section", "study-prompt-output");
  searchResults.hidden = true;
  mountPrompt({ label: "Archive", placeholder: "Find related saved reels…", submit: async (prompt) => {
    const result = await scopedPrompt("archive", prompt);
    captureRetrieved(result.items);
    searchResults.replaceChildren(el("h2", "section-title", result.title), status(result.summary),
      ...result.items.map((item) => reelRow(item, "")));
    searchResults.hidden = false;
  } });
  page.append(link(collectionId ? "← Collection" : "← Archive", parent, "back"), message);
  try {
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(id)) throw new Error("Choose a saved post from Archive.");
    const result = await api("/api/posts?" + new URLSearchParams({ query: `https://www.instagram.com/reel/${id}/` }));
    const reel = result.items[0];
    if (!reel) throw new Error("This post could not be found in Archive.");
    message.remove();
    const caption = el("p", "excerpt", reel.caption || "The export did not include a caption.");
    const note = status();
    page.append(heading("", "Saved post.", reel.reel_id), caption);
    if (reel.collections.length) page.append(el("p", "desc", reel.collections.join(" · ")));
    if (reel.saved_timestamp) {
      const savedDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(reel.saved_timestamp * 1000));
      page.append(el("p", "desc", "Saved " + savedDate));
    }
    const external = original(reel.url);
    if (external) page.append(external);
    page.append(el("h2", "section-title", "Personal collections"), note, searchResults);
    const groups = await collectionMetadata("personal");
    if (!groups.length) {
      note.textContent = "Create a personal collection to organize this post.";
      page.append(link("Open Collections", "/archive/collections", "back"));
      return;
    }
    const form = el("form", "inline-form");
    const select = el("select");
    select.setAttribute("aria-label", "Personal collection");
    for (const group of groups) {
      const option = el("option", "", group.name);
      option.value = group.collection_id;
      select.append(option);
    }
    const add = action("Add");
    const remove = action("Remove");
    add.type = remove.type = "submit";
    form.append(select, add, remove);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      add.disabled = remove.disabled = true;
      try {
        const result = await api("/api/membership", { collection_id: Number(select.value),
          reel_id: reel.reel_id, add: event.submitter === add });
        note.textContent = result.in_collection ? "Post is in this collection." : "Post is outside this collection.";
      } catch (error) { note.textContent = error.message; }
      finally { add.disabled = remove.disabled = false; }
    });
    page.append(form);
  } catch (error) { if (!message.isConnected) page.append(message); message.textContent = error.message; }
}

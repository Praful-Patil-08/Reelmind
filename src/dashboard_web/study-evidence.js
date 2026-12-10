import { setAskContext } from "./study-ask.js";
import { action, api, el, filterBar, heading, link, original, page, readSession, setBackHandler, stamp, status, writeSession } from "./study-common.js";

const PALETTES = [
  ["#51645a", "#253b36", "#c7b59c"],
  ["#454758", "#242935", "#ac9e89"],
  ["#8e6049", "#563c31", "#d1a77c"],
  ["#4b5c45", "#222b26", "#c6bd94"],
  ["#735a66", "#373136", "#c5a3a0"],
];

function shortTitle(reel) {
  const raw = (reel?.caption || "").replace(/\s+/g, " ").trim();
  if (!raw) return reel?.reel_id || "Saved reel";
  return raw.length > 52 ? `${raw.slice(0, 50)}…` : raw;
}

function escapeXml(value) {
  return String(value).replace(/[<>&"']/g, (ch) => ({
    "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&apos;",
  }[ch]));
}

const posterFallbackUrls = new Map();

function fallbackPoster(reel, index = 0) {
  const key = reel?.reel_id || `idx-${index}`;
  if (posterFallbackUrls.has(key)) return posterFallbackUrls.get(key);
  const [c1, c2, ink] = PALETTES[index % PALETTES.length];
  const label = escapeXml(shortTitle(reel).slice(0, 26));
  const sub = escapeXml(reel?.reel_id || "REEL");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="216" height="384" viewBox="0 0 216 384">` +
    `<defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="${c1}"/><stop offset="1" stop-color="${c2}"/></linearGradient></defs>` +
    `<rect width="216" height="384" fill="url(#g)"/>` +
    `<circle cx="108" cy="148" r="36" fill="none" stroke="${ink}" stroke-opacity=".35"/>` +
    `<circle cx="108" cy="148" r="18" fill="${ink}" fill-opacity=".22"/>` +
    `<text x="108" y="318" font-family="Georgia,serif" font-size="13" text-anchor="middle" fill="${ink}">${label}</text>` +
    `<text x="108" y="346" font-family="sans-serif" font-size="9" letter-spacing="2" text-anchor="middle" fill="${ink}" opacity=".75">${sub}</text>` +
    `</svg>`;
  const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
  posterFallbackUrls.set(key, url);
  return url;
}

function attachPoster(img, reel, index, onMissing) {
  const fallback = fallbackPoster(reel, index);
  img.src = "/api/evidence/frame?" + new URLSearchParams({ reel_id: reel.reel_id });
  img.addEventListener("error", () => {
    if (img.src !== fallback) img.src = fallback;
    if (typeof onMissing === "function") onMissing();
  }, { once: true });
}

export function keepDiscovery(title, body, sources, output) {
  const keep = action("Keep in Ideas", async () => {
    keep.disabled = true;
    try {
      await api("/api/ideas", {
        title: title.slice(0, 160), body: body.slice(0, 2000), sources: [...new Set(sources)].slice(0, 6),
      });
      keep.textContent = "Kept in Ideas ✓";
      output.textContent = "Saved to Ideas.";
    } catch (error) {
      output.textContent = error.message;
      keep.disabled = false;
    }
  }, "btn");
  return keep;
}

export function ideas() {
  const form = el("form");
  form.id = "remark-form";
  const field = el("textarea");
  field.id = "remark";
  field.setAttribute("aria-label", "Personal remark");
  field.placeholder = "What stayed with you today?";
  field.required = true;
  field.maxLength = 2000;
  const save = action("Keep remark");
  save.type = "submit";
  save.disabled = true;
  form.append(field, save);
  const message = status();
  const journal = el("section");
  journal.setAttribute("aria-label", "Journal entries");
  journal.setAttribute("aria-live", "polite");
  let filter = "all";
  let saved = [];
  const inquiries = readSession("reelmind.inquiries", []).map((item) => ({
    title: item.prompt, body: item.summary, created_at: item.created_at, inquiry: true, sources: [],
  }));

  function render() {
    const typed = [...saved, ...inquiries]
      .sort((a, b) => b.created_at - a.created_at)
      .filter((item) => filter === "all" || (item.inquiry ? "inquiry" : item.title ? "discovery" : "remark") === filter);
    journal.replaceChildren(...typed.map((item) => {
      const card = el("article", "journal");
      if (item.id) card.id = "idea-" + item.id;
      const date = new Date(item.created_at * 1000);
      const timeNode = el("time", "", new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date));
      timeNode.dateTime = date.toISOString();
      const category = item.inquiry ? "Inquiry in this tab" : item.title ? "Saved discovery" : "Personal remark";
      card.append(el("div", "eyebrow", category), timeNode);
      if (item.title) card.append(el("h3", "", item.title));
      card.append(el("p", "", item.body));
      for (const href of item.sources) { const source = original(href); if (source) card.append(source); }
      return card;
    }));
    if (!typed.length) journal.append(status("No entries in this view yet."));
  }

  const filters = filterBar(
    [["all", "All"], ["inquiry", "Inquiries"], ["remark", "Remarks"], ["discovery", "Saved discoveries"]],
    (value) => { filter = value; render(); },
  );

  setAskContext({
    key: "ideas",
    label: "Personal notes & discoveries",
    scope: "ideas",
    placeholder: "Ask about your notes…",
    suggestion: "Summarize my notes",
    onResult: (result) => {
      if (result?.saved) {
        saved = [result.saved, ...saved.filter((item) => item.id !== result.saved.id)];
        render();
      }
    },
  });

  page.append(heading("", "Ideas.", "Your thoughts, questions and discoveries."), form, message, filters, journal);
  api("/api/ideas").then(({ items }) => { saved = items; render(); })
    .catch((error) => { message.textContent = error.message; render(); })
    .finally(() => { save.disabled = false; });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (save.disabled) return;
    save.disabled = true;
    try {
      const item = await api("/api/ideas", { body: field.value });
      saved.unshift(item);
      field.value = "";
      message.textContent = "Remark saved.";
      field.focus();
      render();
    } catch (error) { message.textContent = error.message; }
    finally { save.disabled = false; }
  });
}

export function observatory() {
  const study = document.getElementById("study");
  const studyPage = document.getElementById("study-page");
  study.classList.add("observatory-shell");
  studyPage.classList.remove("inner");
  studyPage.classList.add("observatory-page");

  let retrieved = readSession("reelmind.retrieved", []);
  const obsQuery = readSession("reelmind.observatory-query");
  let isCurated = Boolean(obsQuery?.curated);
  const keptSet = new Set();
  const evidenceCache = new Map();

  const intro = el("div", "obs-intro");
  intro.append(
    el("h1", "", "Observatory."),
    el("p", "", obsQuery?.summary || "Look beyond the moving pictures."),
  );

  const rest = el("section", "workspace");
  rest.id = "obs-rest";
  const collection = el("section");
  collection.id = "obs-collection";
  collection.hidden = true;
  const detail = el("section");
  detail.id = "obs-detail";
  detail.hidden = true;

  const dialog = el("dialog", "transcript-dialog");
  dialog.id = "transcript-dialog";
  dialog.setAttribute("aria-labelledby", "transcript-heading");
  dialog.innerHTML = `
    <div class="dialoghead">
      <div><h2 id="transcript-heading">Transcript.</h2><p id="transcript-title"></p></div>
      <button type="button" class="close" id="transcript-close" aria-label="Close transcript">×</button>
    </div>
    <div id="transcript-body"></div>`;

  page.replaceChildren(intro, rest, collection, detail, dialog);

  if (!retrieved.length) {
    const empty = el("div", "glass-archive");
    empty.append(
      el("h2", "", "No retrieved reels yet."),
      el("p", "desc", "Search your archive from Curiosity or Archive to bring reels into Observatory."),
      link("Open Archive", "/archive", "btn"),
    );
    rest.append(empty);
    setAskContext({
      key: "observatory-empty",
      label: "Observatory",
      scope: "homepage",
      placeholder: "Search your saved reels…",
      suggestion: "What did I save about AI agents?",
    });
    return;
  }

  const PAGE_SIZE = 12;
  let totalCount = Math.max(retrieved.length, Number(obsQuery?.total) || 0);
  let totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));
  let currentPage = 0;
  let pageVersion = 0;
  const pageCache = new Map();
  for (let p = 0; p < Math.ceil(retrieved.length / PAGE_SIZE); p += 1) {
    const slice = retrieved.slice(p * PAGE_SIZE, (p + 1) * PAGE_SIZE);
    if (slice.length) pageCache.set(p, slice);
  }

  let view = totalCount === 1 ? "detail" : "rest";
  let selected = 0;
  let version = 0;
  let pollTimer = null;
  let savedScrollY = 0;

  function stopPolling() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function cleanFilters() {
    const raw = obsQuery?.filters || {};
    const out = {};
    for (const key of ["query", "saved_after", "saved_before", "collection_id"]) {
      if (raw[key] !== undefined && raw[key] !== null && raw[key] !== "") {
        out[key] = String(raw[key]);
      }
    }
    return out;
  }

  async function ensurePageLoaded(pageIndex) {
    if (pageCache.has(pageIndex)) return pageCache.get(pageIndex);
    const params = new URLSearchParams({ ...cleanFilters(), offset: String(pageIndex * PAGE_SIZE) });
    const result = await api("/api/posts?" + params);
    const items = result.items || [];
    pageCache.set(pageIndex, items);
    if (typeof result.total === "number" && result.total > 0) {
      totalCount = Math.max(totalCount, result.total);
      totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));
    }
    for (let i = 0; i < items.length; i += 1) {
      const globalIdx = pageIndex * PAGE_SIZE + i;
      retrieved[globalIdx] = items[i];
    }
    writeSession("reelmind.retrieved", retrieved.filter(Boolean).slice(0, 240));
    return items;
  }

  // Build Glass Archive stack when multiple reels are retrieved
  const glass = el("div", "glass-archive");
  glass.append(el("h2", "", "Explore your retrievals."));
  const trigger = el("button", "collection-trigger");
  trigger.type = "button";
  trigger.id = "open-stack";
  trigger.setAttribute("aria-label", `Explore all ${totalCount} retrieved reels`);
  const deck = el("span", "deck");
  deck.id = "obs-deck";
  deck.append(el("span", "glass-enclosure"), el("span", "count-badge", `${totalCount} reels`));
  deck.firstElementChild.setAttribute("aria-hidden", "true");
  deck.lastElementChild.setAttribute("aria-hidden", "true");

  const poses = [[1, 35, -16, 0, 0.94], [2, 18, -9, 0, 0.98], [3, -19, 8, 0, 0.98], [0, -2, 3, 0, 1.02]];
  for (const [i, x, y, r, s] of poses) {
    if (i >= retrieved.length) continue;
    const card = el("div", "deck-card" + (i === 0 ? " lead" : ""));
    card.style.setProperty("--x", `${x}px`);
    card.style.setProperty("--y", `${y}px`);
    card.style.setProperty("--r", `${r}deg`);
    card.style.setProperty("--s", String(s));
    const img = el("img");
    img.alt = "";
    attachPoster(img, retrieved[i], i);
    card.append(img);
    deck.append(card);
  }

  const stackLabel = el("span", "stack-label");
  stackLabel.innerHTML = `Explore collection <svg viewBox="0 0 16 16" fill="none" stroke-width="1.4" aria-hidden="true"><path d="M4 12 12 4M5 4h7v7"/></svg>`;
  trigger.append(deck, stackLabel);
  glass.append(trigger);
  rest.append(glass);

  // Build Collection gallery with loading bar & dot pagination
  const colHead = el("div", "section-head");
  const colHeading = el("h2", "", `${totalCount} retrieved reels.`);
  const collapseBtn = action("Close collection ×", () => navigate("rest"), "back");
  colHead.append(colHeading, collapseBtn);

  const loadbar = el("div", "obs-loadbar");
  loadbar.setAttribute("role", "status");
  loadbar.setAttribute("aria-label", "Loading reels");
  loadbar.append(el("div", "obs-loadbar-fill"));

  const gallery = el("div", "gallery");
  const pager = el("nav", "pager");
  pager.setAttribute("aria-label", "Collection pages");
  const pagerError = status();
  collection.append(colHead, loadbar, gallery, pagerError, pager);

  function renderPager() {
    pager.hidden = totalPages <= 1;
    if (totalPages <= 1) return;
    const prevBtn = action("← Prev", () => openCollectionPage(currentPage - 1), "pager-btn");
    prevBtn.disabled = currentPage <= 0;

    const dots = el("div", "pager-dots");
    const maxDots = 9;
    let start = Math.max(0, currentPage - Math.floor(maxDots / 2));
    const end = Math.min(totalPages, start + maxDots);
    start = Math.max(0, end - maxDots);
    for (let p = start; p < end; p += 1) {
      const dot = el("button", "pager-dot");
      dot.type = "button";
      dot.setAttribute("aria-label", `Page ${p + 1} of ${totalPages}`);
      if (p === currentPage) dot.setAttribute("aria-current", "page");
      dot.addEventListener("click", () => openCollectionPage(p));
      dots.append(dot);
    }
    dots.append(el("span", "pager-info", `${currentPage + 1} / ${totalPages}`));

    const nextBtn = action("Next →", () => openCollectionPage(currentPage + 1), "pager-btn");
    nextBtn.disabled = currentPage >= totalPages - 1;
    pager.replaceChildren(prevBtn, dots, nextBtn);
  }

  function renderGalleryItems(items, pageIndex) {
    colHeading.textContent = `${totalCount} retrieved reels.`;
    gallery.replaceChildren();
    items.forEach((reel, idx) => {
      const globalIndex = pageIndex * PAGE_SIZE + idx;
      const poster = el("button", "poster");
      poster.type = "button";
      poster.style.setProperty("--i", String(idx));
      poster.setAttribute("aria-label", `Open reel ${globalIndex + 1}: ${shortTitle(reel)}`);
      const img = el("img");
      img.loading = "lazy";
      img.alt = shortTitle(reel);
      const badge = el("span", "poster-status", "No frame");
      badge.hidden = true;
      attachPoster(img, reel, globalIndex, () => { badge.hidden = false; });
      poster.append(
        img,
        el("span", "index", String(globalIndex + 1).padStart(2, "0")),
        badge,
        el("p", "", shortTitle(reel)),
      );
      poster.addEventListener("click", () => navigate("detail", globalIndex));
      gallery.append(poster);
    });
    renderPager();
  }

  async function openCollectionPage(pageIndex) {
    if (pageIndex < 0 || pageIndex >= totalPages) return;
    const reqVersion = ++pageVersion;
    pagerError.textContent = "";
    if (!gallery.style.minHeight && gallery.offsetHeight) {
      gallery.style.minHeight = `${gallery.offsetHeight}px`;
    }
    const cached = pageCache.get(pageIndex);
    if (cached) {
      currentPage = pageIndex;
      renderGalleryItems(cached, pageIndex);
      syncAskContext();
      return;
    }
    loadbar.classList.add("is-loading");
    try {
      const items = await ensurePageLoaded(pageIndex);
      if (reqVersion !== pageVersion) return;
      currentPage = pageIndex;
      renderGalleryItems(items, pageIndex);
      syncAskContext();
    } catch (error) {
      if (reqVersion === pageVersion) pagerError.textContent = error.message;
    } finally {
      if (reqVersion === pageVersion) loadbar.classList.remove("is-loading");
    }
  }

  renderGalleryItems(pageCache.get(0) || retrieved.slice(0, PAGE_SIZE), 0);

  // Build Detail view
  const detailHead = el("div", "section-head");
  const detailNav = el("div", "detail-nav");
  const prevReelBtn = action("‹ Prev", async () => {
    if (selected > 0) await navigateToReel(selected - 1);
  }, "pager-btn");
  const posLabel = el("span", "muted");
  const nextReelBtn = action("Next ›", async () => {
    if (selected + 1 < totalCount) await navigateToReel(selected + 1);
  }, "pager-btn");
  detailNav.append(prevReelBtn, posLabel, nextReelBtn);
  detailHead.append(detailNav);

  async function navigateToReel(globalIndex) {
    const targetPage = Math.floor(globalIndex / PAGE_SIZE);
    if (!pageCache.has(targetPage)) {
      toast.replaceChildren(el("span", "loading-indicator"), el("span", "", "Loading next reels…"));
      await ensurePageLoaded(targetPage);
    }
    currentPage = targetPage;
    renderGalleryItems(pageCache.get(targetPage) || [], targetPage);
    navigate("detail", globalIndex);
  }

  const detailGrid = el("div", "detail");
  const viewer = el("div", "viewer");
  const heroImg = el("img");
  heroImg.id = "obs-hero";
  heroImg.alt = "Selected reel poster";
  viewer.append(heroImg);

  const details = el("div", "details");
  const eyebrow = el("div", "eyebrow", "Selected reel");
  const reelTitle = el("h2");
  const description = el("p");
  const actions = el("div", "actions");
  const toast = el("div", "toast");
  toast.setAttribute("role", "status");
  details.append(eyebrow, reelTitle, description, actions, toast);
  detailGrid.append(viewer, details);
  detail.append(detailHead, detailGrid);

  function applyCuratedReels(curatedReels) {
    if (!Array.isArray(curatedReels)) return;
    retrieved = curatedReels;
    isCurated = true;
    totalCount = curatedReels.length;
    totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));
    currentPage = 0;
    pageCache.clear();
    for (let p = 0; p < Math.ceil(retrieved.length / PAGE_SIZE); p += 1) {
      const slice = retrieved.slice(p * PAGE_SIZE, (p + 1) * PAGE_SIZE);
      if (slice.length) pageCache.set(p, slice);
    }
    writeSession("reelmind.retrieved", retrieved);
    writeSession("reelmind.observatory-query", {
      ...(obsQuery || {}),
      total: totalCount,
      filters: null,
      curated: true,
    });
    const badge = deck.querySelector(".count-badge");
    if (badge) badge.textContent = `${totalCount} reels`;
    trigger.setAttribute("aria-label", `Explore all ${totalCount} retrieved reels`);
    intro.querySelector("p").textContent = totalCount
      ? `Filtered to ${totalCount} matching reel${totalCount === 1 ? "" : "s"}.`
      : "No reels matched that filter.";
    gallery.style.minHeight = "";
    renderGalleryItems(pageCache.get(0) || [], 0);
    if (totalCount === 1) {
      navigate("detail", 0);
    } else if (view === "detail") {
      navigate("collection");
    } else {
      syncAskContext();
    }
  }

  function syncAskContext() {
    if (view === "detail") {
      const reel = retrieved[selected];
      setAskContext({
        key: `reel-${reel.reel_id}`,
        label: shortTitle(reel),
        scope: "observatory",
        reelIds: [reel.reel_id],
        items: [reel],
        placeholder: "Ask about this reel…",
      });
    } else {
      const loaded = retrieved.filter(Boolean);
      setAskContext({
        key: "observatory-stack",
        label: `${totalCount} retrieved reels`,
        scope: "observatory",
        reelIds: loaded.map((r) => r.reel_id),
        items: loaded,
        filters: isCurated ? null : cleanFilters(),
        curated: isCurated,
        placeholder: "Ask about these reels…",
        onResult: (response) => {
          if (Array.isArray(response?.curated_reels)) {
            applyCuratedReels(response.curated_reels);
          }
        },
      });
    }
  }

  function showProgress(message, elapsedS) {
    const timing = elapsedS > 0 ? ` (${Math.round(elapsedS)}s)` : "";
    toast.replaceChildren(
      el("span", "loading-indicator"),
      el("span", "", `${message}${timing}`),
    );
  }

  async function pollAnalysis(reel, currentVersion, analyzeBtn) {
    stopPolling();
    if (currentVersion !== version) return;
    try {
      const job = await api("/api/analyze?" + new URLSearchParams({ reel_id: reel.reel_id }));
      if (currentVersion !== version) return;
      if (job.status === "running") {
        showProgress(job.message || "Analyzing reel…", job.elapsed_s || 0);
        pollTimer = setTimeout(() => pollAnalysis(reel, currentVersion, analyzeBtn), 1200);
        return;
      }
      if (job.status === "completed") {
        const report = await api("/api/evidence?" + new URLSearchParams({ reel_id: reel.reel_id }));
        evidenceCache.set(reel.reel_id, report);
        if (currentVersion === version) renderDetail(selected, report);
        return;
      }
      if (job.status === "failed") {
        toast.textContent = job.error || job.message || "Reel analysis failed.";
        if (analyzeBtn) {
          analyzeBtn.disabled = false;
          analyzeBtn.textContent = "Retry analysis";
        }
      }
    } catch (error) {
      if (currentVersion === version) {
        toast.textContent = error.message;
        if (analyzeBtn) {
          analyzeBtn.disabled = false;
          analyzeBtn.textContent = "Retry analysis";
        }
      }
    }
  }

  async function startAnalysis(reel, analyzeBtn) {
    const currentVersion = version;
    stopPolling();
    if (analyzeBtn) {
      analyzeBtn.disabled = true;
      analyzeBtn.textContent = "Analyzing…";
    }
    showProgress("Starting reel analysis…", 0);
    try {
      const job = await api("/api/analyze", { reel_id: reel.reel_id });
      if (currentVersion !== version) return;
      if (job.status === "completed") {
        const report = await api("/api/evidence?" + new URLSearchParams({ reel_id: reel.reel_id }));
        evidenceCache.set(reel.reel_id, report);
        if (currentVersion === version) renderDetail(selected, report);
        return;
      }
      pollTimer = setTimeout(() => pollAnalysis(reel, currentVersion, analyzeBtn), 800);
    } catch (error) {
      if (currentVersion === version) {
        toast.textContent = error.message;
        if (analyzeBtn) {
          analyzeBtn.disabled = false;
          analyzeBtn.textContent = "Retry analysis";
        }
      }
    }
  }

  function openTranscriptModal(reel, report) {
    savedScrollY = window.scrollY;
    dialog.querySelector("#transcript-title").textContent = shortTitle(reel);
    const body = dialog.querySelector("#transcript-body");
    body.replaceChildren();

    if (report?.frame?.url) {
      const visual = el("img", "dialog-visual");
      visual.src = report.frame.url;
      visual.alt = "Extracted evidence frame";
      body.append(visual);
    }

    const segments = report?.segments || [];
    const ocr = report?.ocr || "";
    if (!segments.length && !ocr) {
      const msg = report?.state === "ready"
        ? "No spoken words or on-screen text were detected in this reel."
        : "Analysis is needed for this reel. Run Analyze reel to extract speech and on-screen text.";
      body.append(el("p", "", msg));
    } else {
      if (ocr) {
        const ocrRow = el("div", "passage");
        ocrRow.append(el("span", "", "OCR"), el("div", "", `On-screen text: ${ocr}`));
        body.append(ocrRow);
      }
      for (const seg of segments) {
        const row = el("div", "passage");
        row.append(el("span", "", stamp(seg.start_s)), el("div", "", seg.text));
        body.append(row);
      }
    }
    dialog.showModal();
    dialog.querySelector("#transcript-close").focus({ preventScroll: true });
  }

  function renderDetail(index, report) {
    const reel = retrieved[index];
    const currentVersion = version;
    const job = report?.analysis;
    const isRunning = job?.status === "running";
    const isFailed = job?.status === "failed";

    attachPoster(heroImg, reel, index);
    prevReelBtn.hidden = totalCount <= 1;
    nextReelBtn.hidden = totalCount <= 1;
    prevReelBtn.disabled = index <= 0;
    nextReelBtn.disabled = index >= totalCount - 1;
    posLabel.textContent = `${String(index + 1).padStart(2, "0")} / ${String(totalCount).padStart(2, "0")}`;
    reelTitle.textContent = shortTitle(reel);
    description.textContent = reel.caption || (reel.collections?.length ? reel.collections.join(" · ") : "No caption was included in this export.");

    actions.replaceChildren();
    const transcriptBtn = action("View transcript ↗", () => {
      openTranscriptModal(reel, evidenceCache.get(reel.reel_id) || report);
    }, "btn");
    actions.append(transcriptBtn);

    if (report && report.state === "ready") {
      toast.textContent = "";
    } else if (report && report.state !== "ready") {
      const analyzeBtn = action(isRunning ? "Analyzing…" : isFailed ? "Retry analysis" : "Analyze reel", () => {
        startAnalysis(reel, analyzeBtn);
      }, "btn primary");
      analyzeBtn.disabled = isRunning;
      actions.append(analyzeBtn);
      if (isRunning) {
        showProgress(job.message || "Analyzing reel…", job.elapsed_s || 0);
        pollTimer = setTimeout(() => pollAnalysis(reel, currentVersion, analyzeBtn), 800);
      } else if (isFailed) {
        toast.textContent = job.error || "Reel analysis failed.";
      }
    }

    const r = report || {};
    const excerptText = (r.segments || []).slice(0, 4).map((s) => `${stamp(s.start_s)} ${s.text}`)
      .concat(r.ocr ? [r.ocr] : []).join("\n") || reel.caption || reel.reel_id;
    const keepBtn = keepDiscovery(shortTitle(reel), excerptText, reel.url ? [reel.url] : [], toast);
    if (keptSet.has(reel.reel_id)) {
      keepBtn.textContent = "Kept in Ideas ✓";
      keepBtn.disabled = true;
    }
    keepBtn.addEventListener("click", () => keptSet.add(reel.reel_id));
    actions.append(keepBtn);

    const ext = original(reel.url);
    if (ext) {
      ext.className = "link";
      actions.append(ext);
    }
  }

  async function loadDetail(index) {
    stopPolling();
    const currentVersion = ++version;
    const reel = retrieved[index];
    toast.textContent = "";
    renderDetail(index, evidenceCache.get(reel.reel_id) || null);
    try {
      const report = await api("/api/evidence?" + new URLSearchParams({ reel_id: reel.reel_id }));
      evidenceCache.set(reel.reel_id, report);
      if (currentVersion === version && view === "detail" && selected === index) {
        renderDetail(index, report);
      }
    } catch (error) {
      if (currentVersion === version) toast.textContent = error.message;
    }
  }

  function navigate(nextView, index = selected) {
    stopPolling();
    view = nextView;
    selected = index;
    rest.hidden = nextView !== "rest";
    collection.hidden = nextView !== "collection";
    detail.hidden = nextView !== "detail";
    if (nextView === "detail") loadDetail(index);
    syncAskContext();
    window.scrollTo(0, 0);
    const focusTarget = nextView === "collection" ? collapseBtn : nextView === "detail" ? (document.querySelector("#study-page > .back") || detailTitle) : trigger;
    focusTarget?.focus?.({ preventScroll: true });
  }

  setBackHandler(() => {
    if (view === "detail" && totalCount > 1) {
      navigate("collection");
      return true;
    }
    if (view === "collection") {
      navigate("rest");
      return true;
    }
    return false;
  });

  trigger.addEventListener("click", () => {
    const from = deck.getBoundingClientRect();
    navigate("collection");
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    for (const [i, poster] of [...gallery.children].entries()) {
      if (i > 5) break;
      const to = poster.getBoundingClientRect();
      const x = from.left + from.width / 2 - to.left - to.width / 2;
      const y = from.top + from.height / 2 - to.top - to.height / 2;
      poster.style.animation = "none";
      const anim = poster.animate(
        [{ opacity: 0, transform: `translate(${x * 0.55}px, ${y * 0.55}px) scale(.68)` }, { opacity: 1, transform: "none" }],
        { duration: 370, delay: i * 35, easing: "cubic-bezier(.22,.7,.22,1)", fill: "both" },
      );
      anim.onfinish = () => {
        anim.cancel();
        poster.style.animation = "none";
      };
    }
  });

  dialog.querySelector("#transcript-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
  dialog.addEventListener("close", () => {
    window.scrollTo(0, savedScrollY);
    actions.querySelector("button")?.focus({ preventScroll: true });
  });

  navigate(view, selected);
}

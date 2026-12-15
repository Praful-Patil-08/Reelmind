import { setAskContext } from "./study-ask.js";
import { accountKey, action, api, el, filterBar, frameUrl, heading, link, original, page, readSession, setBackHandler, stamp, status, storageKey, writeSession } from "./study-common.js";
import { savedReelSearch } from "./study-prompt.js";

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
  img.addEventListener("error", () => {
    if (img.src !== fallback) img.src = fallback;
    if (typeof onMissing === "function") onMissing();
  }, { once: true });
  img.src = frameUrl(reel.reel_id);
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

  const shell = el("div", "screen-shell");
  const toolbar = el("div", "screen-toolbar");
  toolbar.innerHTML = '<span class="screen-location"><span class="screen-led" aria-hidden="true"></span> Observatory <span class="screen-slash">/</span> Workspace</span><span class="screen-label">ReelMind</span>';
  const content = el("div", "screen-content");
  content.append(intro, rest, collection, detail);
  shell.append(toolbar, content);
  page.replaceChildren(shell);

  try {
    if (readSession("reelmind.enter-observatory")) {
      sessionStorage.removeItem(storageKey("reelmind.enter-observatory"));
      if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
        shell.animate(
          [
            { clipPath: "inset(24% 28% 24% 28% round 5px)", opacity: 0.85 },
            { clipPath: "inset(0px 0px 0px 0px round 13px)", opacity: 1 },
          ],
          { duration: 340, easing: "cubic-bezier(.22,.75,.22,1)", fill: "both" },
        );
      }
    }
  } catch {
    // Ignore storage errors.
  }

  if (!retrieved.length) {
    const empty = el("div", "glass-archive");
    empty.append(
      el("h2", "", "Find a reel to explore."),
      savedReelSearch(),
      link("Browse all saved reels", "/archive?view=reels", "back"),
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
  const batchBar = el("div", "obs-batch");
  const batchLabel = el("span");
  batchLabel.setAttribute("role", "status");
  let batchTimer, batchVersion = 0, nextAction = null;
  const batchAction = accountKey && !document.querySelector('meta[name="reelmind-public-reels"]')
    ? "Analyze uploaded clips" : "Analyze all";
  const batchButton = action(batchAction, () => refreshBatch(nextAction), "btn primary");
  batchBar.append(batchButton, batchLabel);
  intro.append(batchBar);

  async function refreshBatch(command = "status") {
    clearTimeout(batchTimer);
    const generation = ++batchVersion;
    batchBar.hidden = view === "detail" || totalCount <= 1;
    if (totalCount <= 1) return;
    batchButton.hidden = totalCount > 240;
    if (batchButton.hidden) {
      batchLabel.textContent = "Narrow your search to analyze up to 240 reels together.";
      return;
    }
    if (command !== "status" || !nextAction) batchButton.disabled = true;
    try {
      for (let page = 0; page < totalPages; page++) {
        await ensurePageLoaded(page);
        if (generation !== batchVersion) return;
      }
      const ids = [...new Set(retrieved.filter(Boolean).map(item => item.reel_id))];
      if (ids.length !== totalCount) throw new Error("Refresh the search to update these reels.");
      const body = command === "start" ? { start: true } : { action: command };
      const result = await api("/api/analyze/batch", { reel_ids: ids, ...body });
      if (generation !== batchVersion) return;
      const { ready, total, pending, paused, failed } = result;
      batchLabel.textContent = [ready || pending || paused || failed ? ready + " of " + total + " ready" : "",
        paused ? paused + " paused" : "", failed ? failed + " unavailable" : ""].filter(Boolean).join(" · ");
      nextAction = paused ? "resume" : pending ? "pause" : "start";
      batchButton.textContent = paused ? "Resume" : pending ? "Pause" : failed ? "Retry remaining" : batchAction;
      batchButton.hidden = ready === total;
      if (pending) batchTimer = setTimeout(refreshBatch, 3000);
    } catch (error) {
      if (generation === batchVersion) {
        batchLabel.textContent = error.message;
        nextAction = "status";
        batchButton.textContent = "Refresh";
      }
    } finally {
      if (generation === batchVersion) batchButton.disabled = false;
    }
  }
  window.addEventListener("reelmind-batch", () => refreshBatch());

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
      img.decoding = "async";
      img.loading = idx < 6 ? "eager" : "lazy";
      img.fetchPriority = idx < 6 ? "high" : "low";
      img.alt = "";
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
  const analysisStatus = el("p", "reel-analysis-status");
  analysisStatus.setAttribute("role", "status");
  const description = el("p");
  const actions = el("div", "actions");
  const toast = el("div", "toast");
  toast.setAttribute("role", "status");
  details.append(eyebrow, reelTitle, analysisStatus, description, actions, toast);
  detailGrid.append(details, viewer);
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
    refreshBatch();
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
        curated: isCurated || loaded.length === totalCount,
        placeholder: "Ask about these reels…",
        onResult: (response) => {
          if (Array.isArray(response?.curated_reels)) {
            applyCuratedReels(response.curated_reels);
          }
        },
      });
    }
  }

  function showProgress(message) {
    toast.replaceChildren(
      el("span", "loading-indicator"),
      el("span", "", message || "Reading this reel…"),
    );
  }

  async function pollAnalysis(reel, currentVersion, analyzeBtn) {
    stopPolling();
    if (currentVersion !== version) return;
    try {
      const job = await api("/api/analyze?" + new URLSearchParams({ reel_id: reel.reel_id }));
      if (currentVersion !== version) return;
      if (job.status === "running") {
        showProgress(job.stage === "queued" ? "Waiting to analyze…" : "Reading this reel…");
        pollTimer = setTimeout(() => pollAnalysis(reel, currentVersion, analyzeBtn), 1200);
        return;
      }
      if (job.status === "completed") {
        const report = await api("/api/evidence?" + new URLSearchParams({ reel_id: reel.reel_id }));
        evidenceCache.set(reel.reel_id, report);
        if (currentVersion === version) renderDetail(selected, report);
        return;
      }
      if (job.status === "paused") {
        await loadDetail(selected);
        return;
      }
      if (job.status === "failed") {
        analysisStatus.textContent = "Analysis failed";
        toast.textContent = job.error || job.message || "Reel analysis failed.";
        if (analyzeBtn) {
          analyzeBtn.disabled = false;
          analyzeBtn.textContent = "Retry analysis";
        }
      }
    } catch (error) {
      if (currentVersion === version) {
        analysisStatus.textContent = "Could not check analysis status";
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
    analysisStatus.textContent = "Analysis in progress";
    if (analyzeBtn) {
      analyzeBtn.disabled = true;
      analyzeBtn.textContent = "Analyzing…";
    }
    showProgress("Reading this reel…");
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
        analysisStatus.textContent = "Analysis could not start";
        toast.textContent = error.message;
        if (analyzeBtn) {
          analyzeBtn.disabled = false;
          analyzeBtn.textContent = "Retry analysis";
        }
      }
    }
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
    description.hidden = description.textContent.trim() === reelTitle.textContent.trim();
    let state = "Checking analysis…";
    if (report?.state === "ready") state = "Analysis available";
    else if (isRunning) state = "Analysis in progress";
    else if (isFailed) state = "Analysis failed";
    else if (job?.status === "paused") state = "Analysis paused";
    else if (report?.media_uploaded === false && !report.can_download) state = "Upload an MP4 to analyze this reel";
    else if (report) state = "Analysis needed";
    if (analysisStatus.textContent !== state) analysisStatus.textContent = state;

    actions.replaceChildren();

    if (report && report.state === "ready") {
      toast.textContent = "";
    }
    if (report?.media_uploaded === false && report.state !== "ready") {
      const form = el("form", "account-form");
      const label = el("label", "", "MP4 file");
      const field = el("input");
      field.type = "file";
      field.accept = "video/mp4,.mp4";
      field.required = true;
      label.append(field);
      const upload = action("Upload clip", null, report.can_download ? "btn" : "btn primary");
      upload.type = "submit";
      form.append(label, upload);
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const clip = field.files[0];
        if (!clip || upload.disabled) return;
        upload.disabled = true;
        toast.textContent = "Uploading clip…";
        try {
          const params = new URLSearchParams({ reel_id: reel.reel_id });
          const response = await fetch("/api/media?" + params, {
            method: "POST", headers: { "Content-Type": "video/mp4", "X-ReelMind-Account": accountKey }, body: clip,
          });
          const result = await response.json();
          if (!response.ok) throw new Error(result.error);
          if (currentVersion === version) await loadDetail(index);
        } catch (error) {
          if (currentVersion === version) toast.textContent = error.message || "Could not upload the clip.";
        } finally {
          upload.disabled = false;
        }
      });
      actions.append(form);
    }
    if (report && report.state !== "ready" && (report.media_uploaded !== false || report.can_download)) {
      const analyzeBtn = action(isRunning ? "Analyzing…" : isFailed ? "Retry analysis" : job?.status === "paused" ? "Resume reel" : "Analyze reel", () => {
        startAnalysis(reel, analyzeBtn);
      }, "btn primary");
      analyzeBtn.disabled = isRunning;
      actions.append(analyzeBtn);
      if (isRunning) {
        showProgress(job.stage === "queued" ? "Waiting to analyze…" : "Reading this reel…");
        pollTimer = setTimeout(() => pollAnalysis(reel, currentVersion, analyzeBtn), 800);
      } else if (isFailed) {
        const baseError = job.error || "Video could not be downloaded.";
        toast.textContent = reel.caption ? `${baseError} Ask Me will still use its saved caption.` : baseError;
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

  function prefetchNextReel(nextIndex) {
    if (nextIndex < 0 || nextIndex >= retrieved.length) return;
    const nextReel = retrieved[nextIndex];
    if (!nextReel || evidenceCache.has(nextReel.reel_id)) return;
    const schedule = typeof requestIdleCallback === "function" ? requestIdleCallback : (fn) => setTimeout(fn, 250);
    schedule(() => {
      if (view !== "detail" || evidenceCache.has(nextReel.reel_id)) return;
      api("/api/evidence?" + new URLSearchParams({ reel_id: nextReel.reel_id }))
        .then((report) => { evidenceCache.set(nextReel.reel_id, report); })
        .catch(() => {});
      const warmImg = new Image();
      warmImg.decoding = "async";
      warmImg.fetchPriority = "low";
      warmImg.src = frameUrl(nextReel.reel_id);
    });
  }

  async function loadDetail(index) {
    stopPolling();
    const currentVersion = ++version;
    const reel = retrieved[index];
    toast.textContent = "";
    const cached = evidenceCache.get(reel.reel_id);
    renderDetail(index, cached || null);
    try {
      const report = await api("/api/evidence?" + new URLSearchParams({ reel_id: reel.reel_id }));
      evidenceCache.set(reel.reel_id, report);
      if (currentVersion === version && view === "detail" && selected === index) {
        if (report.analysis?.stage === "queued") {
          api("/api/analyze/batch", { reel_ids: [reel.reel_id], action: "prioritize" }).catch(() => {});
        }
        renderDetail(index, report);
        prefetchNextReel(index + 1);
      }
    } catch (error) {
      if (currentVersion === version) {
        if (!cached) analysisStatus.textContent = "Could not check analysis status";
        toast.textContent = error.message;
      }
    }
  }

  function navigate(nextView, index = selected) {
    stopPolling();
    const returning = view === "detail" && nextView !== "detail";
    view = nextView;
    selected = index;
    batchBar.hidden = nextView === "detail" || totalCount <= 1;
    rest.hidden = nextView !== "rest";
    collection.hidden = nextView !== "collection";
    detail.hidden = nextView !== "detail";
    if (nextView === "detail") loadDetail(index);
    if (returning) refreshBatch();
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

  refreshBatch();
  navigate(view, selected);
}

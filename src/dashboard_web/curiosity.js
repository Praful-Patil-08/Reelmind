import { renderAnswer } from "./study-ask.js";
import { api, el, storageKey, writeSession } from "./study-common.js";
import { beginInquiry, captureRetrieved, mountPrompt } from "./study-prompt.js";
import { mountLivingWindow } from "./living-window.js";

const byId = (id) => document.getElementById(id);
const imageTypes = new Set(["image/jpeg", "image/png", "image/webp"]);

async function verifyImage(file) {
  if (!imageTypes.has(file.type) || file.size > 10 * 1024 * 1024) {
    throw new Error("Choose a JPG, PNG or WebP image up to 10 MB.");
  }
  const header = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const jpeg = header[0] === 0xff && header[1] === 0xd8 && header[2] === 0xff;
  const png = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a].every((byte, i) => header[i] === byte);
  const webp = String.fromCharCode(...header.slice(0, 4)) === "RIFF" &&
    String.fromCharCode(...header.slice(8, 12)) === "WEBP";
  if (!((jpeg && file.type === "image/jpeg") || (png && file.type === "image/png") ||
        (webp && file.type === "image/webp"))) {
    throw new Error("The file contents do not match a supported image.");
  }
}

async function readImage(file) {
  await verifyImage(file);
  const bitmap = await createImageBitmap(file);
  if (!bitmap.width || !bitmap.height || bitmap.width * bitmap.height > 40_000_000) {
    bitmap.close();
    throw new Error("Choose an image under 40 megapixels.");
  }
  return bitmap;
}

function encodeWallpaper(bitmap) {
  const scale = Math.min(1, 1200 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  context.fillStyle = "#111b12";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/webp", 0.85);
}

function wallpaperBlob(encoded) {
  const match = /^data:(image\/(?:webp|png|jpeg));base64,([a-z0-9+/]+={0,2})$/i.exec(encoded);
  if (!match || encoded.length > 2_000_000) throw new Error("Invalid saved wallpaper.");
  return new Blob([Uint8Array.from(atob(match[2]), (char) => char.charCodeAt(0))], { type: match[1] });
}

function setupWallpaper() {
  const key = "reelmind.curiosity.wallpaper";
  const room = document.querySelector(".room");
  const monitor = room.querySelector(".observatory");
  const image = byId("uploadedWallpaper");
  const menu = byId("wallpaperMenu");
  const toggle = byId("wallpaperToggle");
  const picker = byId("wallpaperInput");
  const status = byId("wallpaperStatus");
  let wallpaperUrl;
  let revision = 0;

  function applyWallpaper(encoded) {
    const nextUrl = encoded ? URL.createObjectURL(wallpaperBlob(encoded)) : null;
    if (nextUrl) image.setAttribute("href", nextUrl);
    else image.removeAttribute("href");
    byId("originalWallpaper")?.style.setProperty("display", nextUrl ? "none" : "");
    room.classList.toggle("has-wallpaper", Boolean(nextUrl));
    const glowColor = nextUrl ? "#9e9c86" : "#8b9f75";
    document.querySelectorAll("#monitorGlow stop").forEach((stop) => stop.setAttribute("stop-color", glowColor));
    if (wallpaperUrl) URL.revokeObjectURL(wallpaperUrl);
    wallpaperUrl = nextUrl;
  }

  function openMenu() {
    menu.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    byId("uploadButton").focus();
  }

  function closeMenu(restoreFocus = true) {
    if (menu.hidden) return;
    menu.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    if (restoreFocus) toggle.focus();
  }

  toggle.addEventListener("click", () => menu.hidden ? openMenu() : closeMenu());
  monitor.addEventListener("contextmenu", (event) => { event.preventDefault(); openMenu(); });
  byId("closeWallpaper").addEventListener("click", () => closeMenu());
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeMenu();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!menu.contains(event.target) && !toggle.contains(event.target)) closeMenu(false);
  });
  byId("uploadButton").addEventListener("click", () => picker.click());
  byId("originalButton").addEventListener("click", () => {
    revision += 1;
    applyWallpaper(null);
    try {
      localStorage.removeItem(storageKey(key));
      status.textContent = "Original wallpaper restored.";
    } catch {
      status.textContent = "Original wallpaper restored for this session.";
    }
  });
  picker.addEventListener("change", async () => {
    const file = picker.files[0];
    picker.value = "";
    if (!file) return;
    const current = ++revision;
    try {
      const bitmap = await readImage(file);
      let encoded;
      try { encoded = encodeWallpaper(bitmap); } finally { bitmap.close(); }
      if (current !== revision) return;
      applyWallpaper(encoded);
      try {
        localStorage.setItem(storageKey(key), encoded);
        status.textContent = "Wallpaper saved in this browser.";
      } catch {
        status.textContent = "Wallpaper applied for this session.";
      }
    } catch {
      if (current === revision) status.textContent = "Could not open that image. Choose a valid JPG, PNG or WebP up to 10 MB and 40 megapixels.";
    }
  });
  try { applyWallpaper(localStorage.getItem(storageKey(key))); } catch {
    // A missing or unreadable preference leaves the default artwork visible.
  }
}

function setupHomeSearchAndChat() {
  const CHATS_KEY = "curiosity.homeChats.v1";
  const promptRoot = byId("study-prompt");
  const chatBox = el("section", "home-chat");
  chatBox.setAttribute("aria-label", "Ask Me conversation");
  chatBox.hidden = true;

  const chatHead = el("div", "home-chat-head");
  const headText = el("div");
  headText.append(el("strong", "", "Ask Me."), el("small", "", "Archive, Observatory & Ideas"));
  const headActions = el("div", "home-chat-actions");
  const newChatBtn = el("button", "home-chat-new", "+ New");
  newChatBtn.type = "button";
  newChatBtn.setAttribute("aria-label", "Start a new chat");
  const closeBtn = el("button", "home-chat-close", "−");
  closeBtn.type = "button";
  closeBtn.setAttribute("aria-label", "Minimize chat");
  headActions.append(newChatBtn, closeBtn);
  chatHead.append(headText, headActions);

  const messagesEl = el("div", "home-chat-messages");
  messagesEl.setAttribute("aria-live", "polite");
  chatBox.append(chatHead, messagesEl);

  const popover = el("div", "home-chats-popover");
  popover.setAttribute("role", "dialog");
  popover.setAttribute("aria-label", "Recent chats");
  popover.hidden = true;

  let savedChats = [];
  try {
    const parsed = JSON.parse(localStorage.getItem(storageKey(CHATS_KEY)) || "[]");
    if (Array.isArray(parsed)) savedChats = parsed.filter((c) => c && Array.isArray(c.messages));
  } catch {
    savedChats = [];
  }
  const persistChats = () => {
    try { localStorage.setItem(storageKey(CHATS_KEY), JSON.stringify(savedChats.slice(0, 40))); } catch {}
  };

  let activeThread = null;
  let isOpen = false;
  let showAllChats = false;
  let chatsBtn = null;

  function setOpen(open) {
    isOpen = open;
    chatBox.hidden = !open;
    document.body.classList.toggle("home-chat-open", open);
    if (open) popover.hidden = true;
    if (open && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      chatBox.animate(
        [
          { opacity: 0, transform: "translateY(18px) scale(.985)" },
          { opacity: 1, transform: "none" },
        ],
        { duration: 280, easing: "cubic-bezier(.22,.75,.22,1)", fill: "both" },
      );
    }
    if (open) messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  closeBtn.addEventListener("click", () => setOpen(false));
  newChatBtn.addEventListener("click", () => {
    activeThread = null;
    messagesEl.replaceChildren();
    setOpen(false);
    promptRoot.querySelector("#study-prompt-input")?.focus();
  });

  function looksLikeRetrieval(text) {
    if (/^(?:find|search|show|retrieve|open|list|get|which)\b/i.test(text)) return true;
    if (/^(?:what did i save|what (?:reel|post|video)\b)/i.test(text)) return true;
    const chatRequest = /\b(?:roadmap|learning plan)\b/i.test(text) ||
      /^(?:hi|hello|hey|what|how|why|who|when|where|explain|summarize|create|make|build|tell|can|could|would|do|does|is|are)\b/i.test(text);
    return !chatRequest;
  }

  function appendBubble(role, content, sources = [], evidence) {
    const row = el("div", `home-chat-bubble ${role}`);
    if (role === "user") {
      row.textContent = content;
    } else {
      const body = el("div", "home-chat-md");
      renderAnswer(body, content, evidence);
      row.append(body);
      if (sources.length) {
        const obsBtn = el("button", "home-chat-obs", `Open ${sources.length} reel${sources.length === 1 ? "" : "s"} in Observatory ↗`);
        obsBtn.type = "button";
        obsBtn.addEventListener("click", () => {
          captureRetrieved(sources, false);
          writeSession("reelmind.observatory-query", {
            prompt: activeThread?.messages?.[activeThread.messages.length - 1]?.q || "",
            summary: `Retrieved ${sources.length} reel${sources.length === 1 ? "" : "s"} from your archive.`,
            total: sources.length,
            next_offset: null,
          });
          location.assign("/observatory");
        });
        row.append(obsBtn);
      }
    }
    messagesEl.append(row);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return row;
  }

  function openThread(thread) {
    activeThread = thread;
    messagesEl.replaceChildren();
    for (const turn of thread.messages) {
      appendBubble("user", turn.q);
      appendBubble("ai", turn.a, turn.sources || [], turn);
    }
    popover.hidden = true;
    setOpen(true);
  }

  function renderChatsPopover() {
    popover.replaceChildren();
    popover.classList.toggle("scrollable", showAllChats && savedChats.length > 5);
    const header = el("div", "home-chats-head");
    header.append(el("strong", "", "Recent chats"), el("small", "", `${savedChats.length} saved`));
    popover.append(header);

    if (!savedChats.length) {
      popover.append(el("p", "home-chats-empty", "No saved chats yet. Ask a question to start one."));
      return;
    }

    const list = el("div", "home-chats-list");
    const visible = showAllChats ? savedChats : savedChats.slice(0, 5);
    for (const thread of visible) {
      const item = el("button", "home-chats-item");
      item.type = "button";
      if (activeThread?.id === thread.id) item.classList.add("active");
      const title = el("strong", "", thread.title || "Untitled chat");
      const meta = el("small", "", `${thread.messages.length} msg${thread.messages.length === 1 ? "" : "s"}`);
      item.append(title, meta);
      item.addEventListener("click", () => openThread(thread));
      list.append(item);
    }
    popover.append(list);

    if (savedChats.length > 5 && !showAllChats) {
      const moreBtn = el("button", "home-chats-more", `More (${savedChats.length - 5} more)`);
      moreBtn.type = "button";
      moreBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        showAllChats = true;
        renderChatsPopover();
      });
      popover.append(moreBtn);
    }
  }

  function saveTurn(q, a, sources = [], { claims, excerpts } = {}) {
    if (!activeThread) {
      activeThread = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        title: q.slice(0, 64),
        updatedAt: Date.now(),
        messages: [],
      };
    }
    activeThread.messages.push({ q, a, claims, excerpts, sources: sources.slice(0, 12) });
    activeThread.updatedAt = Date.now();
    savedChats = [activeThread, ...savedChats.filter((c) => c.id !== activeThread.id)];
    persistChats();
  }

  async function submitHomePrompt(prompt) {
    if (!isOpen && looksLikeRetrieval(prompt)) {
      beginInquiry(prompt);
      return;
    }

    if (!isOpen) setOpen(true);
    popover.hidden = true;
    appendBubble("user", prompt);
    const pending = el("div", "home-chat-bubble ai pending");
    pending.innerHTML = '<span class="pulse"></span><span>Thinking across your archive…</span>';
    messagesEl.append(pending);
    messagesEl.scrollTop = messagesEl.scrollHeight;

    try {
      const history = (activeThread?.messages || []).slice(-6).map((m) => ({ q: m.q, a: m.a.slice(0, 1200) }));
      const response = await api("/api/agent", {
        prompt,
        scope: "homepage",
        history,
      });
      pending.remove();

      if (response.mode === "agent") {
        saveTurn(prompt, response.answer, response.sources || [], response);
        appendBubble("ai", response.answer, response.sources || [], response);
      } else {
        const result = response.result || {};
        if (result.kind === "posts" && result.items?.length) {
          captureRetrieved(result.items, false);
          writeSession("reelmind.observatory-query", {
            prompt,
            title: result.title,
            summary: result.summary,
            filters: result.filters,
            total: result.total ?? result.items.length,
            next_offset: result.next_offset ?? null,
          });
          if (!activeThread) {
            location.assign("/observatory");
            return;
          }
          const summary = result.summary || `Found ${result.items.length} matching reels.`;
          saveTurn(prompt, summary, result.items);
          appendBubble("ai", summary, result.items);
        } else {
          const text = result.summary || "No matching details found yet.";
          saveTurn(prompt, text);
          appendBubble("ai", text);
        }
      }
    } catch (error) {
      pending.remove();
      appendBubble("ai", error.message || "Could not reach Ask Me right now.");
    }
  }

  mountPrompt({
    label: "My archive",
    placeholder: "Search saved reels…",
    submit: submitHomePrompt,
  });

  const merged = el("div", "home-merged");
  const formEl = promptRoot.querySelector("#study-search");
  if (formEl) {
    merged.append(chatBox, formEl);
    promptRoot.prepend(popover, merged);
  } else {
    promptRoot.prepend(popover, chatBox);
  }
  const bottomBar = promptRoot.querySelector(".composer .bottom");
  if (bottomBar) {
    chatsBtn = el("button", "home-chat-toggle", "Chats");
    chatsBtn.type = "button";
    chatsBtn.setAttribute("aria-label", "Open saved chats");
    chatsBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = popover.hidden;
      if (willOpen) {
        showAllChats = false;
        renderChatsPopover();
      }
      popover.hidden = !willOpen;
    });
    bottomBar.insertBefore(chatsBtn, bottomBar.querySelector(".send"));
  }

  document.addEventListener("pointerdown", (e) => {
    if (!popover.hidden && !popover.contains(e.target) && e.target !== chatsBtn) {
      popover.hidden = true;
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !popover.hidden) popover.hidden = true;
  });
}

setupHomeSearchAndChat();
setupWallpaper();
mountLivingWindow({
  skyTopId: "home-sky-top",
  skyBottomId: "home-sky-bottom",
  farHillsId: "home-window-hills-far",
  nearHillsId: "home-window-hills-near",
  sunGroupId: "home-window-sun",
  sunDiscId: "home-sun-disc",
  sunHaloId: "home-sun-halo",
  moonGroupId: "home-window-moon",
  starsGroupId: "home-window-stars",
  lampGlowId: "home-lamp-glow",
  lampBeamId: "home-lamp-beam",
  lampBulbId: "home-lamp-bulb",
  lampBulbLit: "#f4d6a2",
  sunBounds: { xMin: 78, xMax: 228, yMin: 20, yMax: 115 },
  onApply: (p, lampLevel, lampOff, lampLit, blendFn) => {
    const day = 1 - p.stars;
    const setAttr = (id, k, v) => byId(id)?.setAttribute(k, String(v));
    setAttr("p-far", "fill", p.far);
    setAttr("p-near", "fill", p.near);
    setAttr("p-stars", "opacity", p.stars);
    setAttr("p-sun", "fill", p.disc);
    setAttr("p-sun", "cx", 49 + day * 51);
    setAttr("p-sun", "cy", 42 + day * 10);
    setAttr("p-daylight", "opacity", p.spill);
    setAttr("p-lamp-glow", "opacity", lampLevel);
    setAttr("p-bulb", "fill", blendFn(lampOff, lampLit, lampLevel));
  },
});

{
  byId("phone-personalize")?.addEventListener("click", () => byId("wallpaperToggle")?.click());
  const markObs = () => {
    try { writeSession("reelmind.enter-observatory", true); } catch {}
  };
  document.querySelector(".hotspot.observatory")?.addEventListener("click", markObs);
  document.querySelector(".portrait-target.pt-observe")?.addEventListener("click", markObs);
}

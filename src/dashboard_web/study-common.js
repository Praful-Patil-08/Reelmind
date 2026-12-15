export const $ = (id) => document.getElementById(id);
export const page = $("study-content");
const count = new Intl.NumberFormat();
export const number = (value) => count.format(value);
export const query = new URLSearchParams(location.search);
export const accountKey = document.querySelector('meta[name="reelmind-account"]')?.content || "";
export const storageKey = (key) => accountKey ? `${accountKey}:${key}` : key;

export function frameUrl(reelId) {
  const params = new URLSearchParams({ reel_id: reelId });
  if (accountKey) params.set("account", accountKey);
  return "/api/evidence/frame?" + params;
}

export function el(tag, classes, content) {
  const node = document.createElement(tag);
  if (classes) node.className = classes;
  if (content !== undefined) node.textContent = content;
  return node;
}

export function link(label, href, classes) {
  const node = el("a", classes, label);
  node.href = href;
  return node;
}

export function original(href) {
  if (!/^https:\/\/www\.instagram\.com\/(?:reel|p|tv)\/[A-Za-z0-9_-]{1,128}\/$/.test(href)) return null;
  const node = link("Open in Instagram ↗", href, "result-source");
  node.target = "_blank";
  node.rel = "noopener noreferrer";
  return node;
}

export function action(label, run, classes = "action") {
  const button = el("button", classes, label);
  button.type = "button";
  if (run) button.addEventListener("click", run);
  return button;
}

export function heading(label, title, description) {
  const group = el("div", "page-heading");
  const text = el("div");
  if (label) text.append(el("div", "eyebrow", label));
  text.append(el("h1", "", title));
  if (description) text.append(el("p", "desc", description));
  group.append(text);
  document.title = title + " | ReelMind";
  return group;
}

export function status(initial = "") {
  const line = el("p", "notice", initial);
  line.setAttribute("role", "status");
  return line;
}

export async function api(path, body, signal) {
  const headers = {};
  if (accountKey) headers["X-ReelMind-Account"] = accountKey;
  const options = { signal, headers };
  if (body !== undefined) {
    options.method = "POST";
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "ReelMind could not complete the request.");
  return data;
}

export function readSession(key, fallback = null) {
  try { return JSON.parse(sessionStorage.getItem(storageKey(key))) ?? fallback; } catch { return fallback; }
}

export function writeSession(key, value) {
  try { sessionStorage.setItem(storageKey(key), JSON.stringify(value)); return true; } catch { return false; }
}

export function filterBar(items, apply, active = items[0][0]) {
  const bar = el("div", "filters");
  for (const [key, label] of items) {
    const button = action(label, () => {
      for (const sibling of bar.children) sibling.setAttribute("aria-pressed", String(sibling === button));
      apply(key);
    }, "action filter");
    button.setAttribute("aria-pressed", String(key === active));
    bar.append(button);
  }
  return bar;
}

export function row({ title, detail, indicator, href, collection = false, onSelect }) {
  const node = href ? link("", href, "record") : action("", onSelect, "record");
  const icon = el("span", collection ? "thumb collection" : "thumb", collection ? "▱" : "▷");
  icon.setAttribute("aria-hidden", "true");
  const info = el("span", "info");
  info.append(el("strong", "", title), el("small", "", detail));
  node.append(icon, info);
  if (indicator) node.append(el("span", "state", indicator));
  return node;
}

export function reelRow(reel, indicator, collection) {
  const params = new URLSearchParams({ id: reel.reel_id });
  if (collection) params.set("collection", collection);
  return row({
    title: reel.caption || "Instagram post",
    detail: reel.collections?.slice(0, 3).join(" · ") || reel.reel_id,
    indicator, href: "/archive/post?" + params,
  });
}

export function stamp(seconds) {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

let activeBackHandler = null;

export function setBackHandler(fn) {
  activeBackHandler = typeof fn === "function" ? fn : null;
}

export function initBackButton() {
  const backLink = document.querySelector("#study-page > .back");
  if (!backLink) return null;
  backLink.textContent = "← Back";
  backLink.addEventListener("click", (event) => {
    if (activeBackHandler && activeBackHandler(event) === true) {
      event.preventDefault();
      return;
    }
    try {
      if (document.referrer && new URL(document.referrer).origin === location.origin && history.length > 1) {
        event.preventDefault();
        history.back();
      }
    } catch {
      // Fall back to href="/" on invalid referrer URLs.
    }
  });
  return backLink;
}

import { setAskContext } from "./study-ask.js";
import { beginInquiry, mountPrompt } from "./study-prompt.js";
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
    room.classList.toggle("has-wallpaper", Boolean(nextUrl));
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
      localStorage.removeItem(key);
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
        localStorage.setItem(key, encoded);
        status.textContent = "Wallpaper saved in this browser.";
      } catch {
        status.textContent = "Wallpaper applied for this session.";
      }
    } catch {
      if (current === revision) status.textContent = "Could not open that image. Choose a valid JPG, PNG or WebP up to 10 MB and 40 megapixels.";
    }
  });
  try { applyWallpaper(localStorage.getItem(key)); } catch {
    // A missing or unreadable preference leaves the default artwork visible.
  }
}

mountPrompt({ label: "My archive", placeholder: "What's on your mind?", submit: (prompt) => beginInquiry(prompt) });
setAskContext({
  key: "homepage",
  label: "Entire library",
  scope: "homepage",
  placeholder: "Ask about your saved reels…",
  suggestion: "What did I save about AI agents?",
});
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
  sunBounds: { xMin: 78, xMax: 228, yMin: 20, yMax: 115 },
});

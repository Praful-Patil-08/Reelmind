// Shared local-time scenery controller for illustrated Curiosity windows.
// Uses the visitor's local device clock; no external APIs or location permissions.

const ARCHIVE_BOUNDS = { xMin: 731, xMax: 931, yMin: 78, yMax: 228 };

export const WINDOW_PALETTES = [
  { h: 0, top: "#142025", bottom: "#344238", far: "#3b493d", near: "#202e26", sun: 0, stars: 1, x: 893, y: 111, disc: "#e0be8c", spill: 0, lamp: 1 },
  { h: 5, top: "#202b38", bottom: "#806d67", far: "#46544b", near: "#293d35", sun: 0, stars: 0.35, x: 747, y: 177, disc: "#e4b58a", spill: 0.08, lamp: 0.9 },
  { h: 7, top: "#7e99a5", bottom: "#ddbf97", far: "#788b74", near: "#4c6453", sun: 1, stars: 0, x: 765, y: 136, disc: "#f3d7a5", spill: 0.55, lamp: 0.35 },
  { h: 10, top: "#8baeba", bottom: "#d4d9bf", far: "#819578", near: "#526c54", sun: 1, stars: 0, x: 798, y: 104, disc: "#f4e2b4", spill: 0.75, lamp: 0.12 },
  { h: 12, top: "#94b8c7", bottom: "#e5e0ba", far: "#879c79", near: "#5a7457", sun: 1, stars: 0, x: 831, y: 94, disc: "#fff2ca", spill: 1, lamp: 0.06 },
  { h: 14, top: "#83a6b5", bottom: "#d0d9bf", far: "#748b78", near: "#4f6959", sun: 1, stars: 0, x: 861, y: 105, disc: "#f1e0b5", spill: 0.72, lamp: 0.15 },
  { h: 16, top: "#7c929e", bottom: "#c0c8ad", far: "#6b8172", near: "#405d52", sun: 1, stars: 0, x: 886, y: 132, disc: "#e8d5af", spill: 0.45, lamp: 0.35 },
  { h: 18.5, top: "#55566c", bottom: "#b58168", far: "#515e56", near: "#35473d", sun: 0.8, stars: 0.07, x: 911, y: 175, disc: "#e9ae80", spill: 0.24, lamp: 0.75 },
  { h: 20, top: "#192832", bottom: "#454c4e", far: "#414f44", near: "#26372e", sun: 0, stars: 0.8, x: 915, y: 188, disc: "#e2b98e", spill: 0.05, lamp: 1 },
  { h: 24, top: "#142025", bottom: "#344238", far: "#3b493d", near: "#202e26", sun: 0, stars: 1, x: 893, y: 111, disc: "#e0be8c", spill: 0, lamp: 1 },
];

function lerp(a, b, t) {
  return a + (b - a) * t;
}

function blendHex(a, b, t) {
  return (
    "#" +
    [1, 3, 5]
      .map((i) =>
        Math.round(lerp(parseInt(a.slice(i, i + 2), 16), parseInt(b.slice(i, i + 2), 16), t))
          .toString(16)
          .padStart(2, "0")
      )
      .join("")
  );
}

export function windowPalette(hour) {
  const h = ((hour % 24) + 24) % 24;
  const end = WINDOW_PALETTES.findIndex((p) => p.h > h);
  const a = WINDOW_PALETTES[end - 1];
  const b = WINDOW_PALETTES[end];
  const t = (h - a.h) / (b.h - a.h);
  const palette = {};
  for (const k of ["top", "bottom", "far", "near", "disc"]) {
    palette[k] = blendHex(a[k], b[k], t);
  }
  for (const k of ["sun", "stars", "x", "y", "spill", "lamp"]) {
    palette[k] = lerp(a[k], b[k], t);
  }
  return palette;
}

export function devWindowHour() {
  if (typeof window === "undefined") return null;
  if (typeof window.__REELMIND_DEV_WINDOW_HOUR === "number" && Number.isFinite(window.__REELMIND_DEV_WINDOW_HOUR)) {
    return window.__REELMIND_DEV_WINDOW_HOUR;
  }
  try {
    const param = new URLSearchParams(window.location.search).get("window_hour");
    if (param !== null && param !== "") {
      const parsed = Number(param);
      if (Number.isFinite(parsed)) return parsed;
    }
    const stored = window.localStorage?.getItem("reelmind.dev.windowHour");
    if (stored !== null && stored !== "") {
      const parsed = Number(stored);
      if (Number.isFinite(parsed)) return parsed;
    }
  } catch {
    // Ignore storage/URL errors in restricted contexts.
  }
  return null;
}

export function automaticLampLevel(hour) {
  const h = ((hour % 24) + 24) % 24;
  const t = h >= 5 && h < 6 ? 6 - h : h >= 18 && h < 19 ? h - 18 : h >= 6 && h < 18 ? 0 : 1;
  return t * t * (3 - 2 * t);
}

export function localDecimalHour(date = new Date()) {
  const override = devWindowHour();
  if (override !== null) return override;
  return date.getHours() + date.getMinutes() / 60 + date.getSeconds() / 3600;
}

function mapCoords(x, y, bounds) {
  if (!bounds) return { x, y };
  const nx = (x - ARCHIVE_BOUNDS.xMin) / (ARCHIVE_BOUNDS.xMax - ARCHIVE_BOUNDS.xMin);
  const ny = (y - ARCHIVE_BOUNDS.yMin) / (ARCHIVE_BOUNDS.yMax - ARCHIVE_BOUNDS.yMin);
  return {
    x: Math.round((bounds.xMin + nx * (bounds.xMax - bounds.xMin)) * 10) / 10,
    y: Math.round((bounds.yMin + ny * (bounds.yMax - bounds.yMin)) * 10) / 10,
  };
}

export function mountLivingWindow(options = {}) {
  const {
    root = document,
    skyTopId = "sky-top",
    skyBottomId = "sky-bottom",
    farHillsId = "window-hills-far",
    nearHillsId = "window-hills-near",
    sunGroupId = "window-sun",
    sunDiscId = "sun-disc",
    sunHaloId = "sun-halo",
    moonGroupId = "window-moon",
    starsGroupId = "window-stars",
    spillColorId = "spill-color",
    spillId = "daylight-spill",
    lampGlowId = null,
    lampGlowScale = 1,
    lampBeamId = "window-lamp-beam",
    lampBeamScale = 1,
    lampBulbId = null,
    lampBulbLit = "#f4d6a2",
    lampBulbOff = "#76654b",
    sunBounds = null,
    onApply = null,
  } = options;

  const get = (id) => (id ? root.getElementById?.(id) || document.getElementById(id) : null);
  const attr = (id, key, value) => {
    const node = get(id);
    if (node) node.setAttribute(key, String(value));
  };

  function apply() {
    const hour = localDecimalHour();
    const p = windowPalette(hour);
    const coords = mapCoords(p.x, p.y, sunBounds);
    attr(skyTopId, "stop-color", p.top);
    attr(skyBottomId, "stop-color", p.bottom);
    attr(farHillsId, "fill", p.far);
    attr(nearHillsId, "fill", p.near);
    attr(sunGroupId, "opacity", p.sun);
    attr(moonGroupId, "opacity", Math.min(1, p.stars * 1.2));
    attr(starsGroupId, "opacity", p.stars);
    for (const id of [sunDiscId, sunHaloId]) {
      attr(id, "cx", coords.x);
      attr(id, "cy", coords.y);
      attr(id, "fill", p.disc);
    }
    attr(spillColorId, "stop-color", p.disc);
    attr(spillId, "opacity", p.spill);

    const lampLevel = automaticLampLevel(hour);
    attr(lampGlowId, "opacity", lampLevel * lampGlowScale);
    attr(lampBeamId, "opacity", lampLevel * lampBeamScale);
    if (lampBulbId) attr(lampBulbId, "fill", blendHex(lampBulbOff, lampBulbLit, lampLevel));
    if (typeof onApply === "function") onApply(p, lampLevel, lampBulbOff, lampBulbLit, blendHex);
  }

  if (typeof window !== "undefined") {
    window.curiosityPreviewTime = (hour = null) => {
      const parsed = hour === null ? null : Number(hour);
      window.__REELMIND_DEV_WINDOW_HOUR = parsed !== null && Number.isFinite(parsed) ? parsed : undefined;
      apply();
    };
  }

  apply();
  const timer = window.setInterval(() => {
    if (!document.hidden) apply();
  }, 60000);
  const onVisibility = () => {
    if (!document.hidden) apply();
  };
  document.addEventListener("visibilitychange", onVisibility);

  return () => {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisibility);
  };
}

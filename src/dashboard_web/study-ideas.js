import { mountLivingWindow } from "./living-window.js";
import { setAskContext } from "./study-ask.js";
import { api, el, original, page, readSession, storageKey } from "./study-common.js";

const IDEAS_ROOM_SVG = `<svg class="desktop-ideas-art" viewBox="0 0 1000 465" fill="none" aria-hidden="true"><defs><linearGradient id="ideas-sky" x2="0" y2="1"><stop id="ideas-top" stop-color="#142025"/><stop id="ideas-bottom" offset="1" stop-color="#344238"/></linearGradient><radialGradient id="ideas-glow"><stop stop-color="#c2a174" stop-opacity=".16"/><stop offset="1" stop-color="#c2a174" stop-opacity="0"/></radialGradient><linearGradient id="ideas-wood" x2="0" y2="1"><stop stop-color="#68543e"/><stop offset="1" stop-color="#3b2d22"/></linearGradient></defs>
<ellipse id="personal-glow" cx="555" cy="244" rx="390" ry="208" fill="url(#ideas-glow)"/><path d="M25 401H975M25 420H975M25 450H975M155 401l-45 64m270-64-18 64m280-64 18 64m165-64 45 64" stroke="#29251f"/><ellipse cx="516" cy="430" rx="350" ry="25" fill="#25271e" stroke="#3e3e2e"/><ellipse cx="516" cy="430" rx="326" ry="18" stroke="#4f503a" stroke-opacity=".6"/>
<g id="portrait-window-source" stroke="#6c5941"><rect x="75" y="75" width="195" height="192" rx="3" fill="#30271d"/><rect x="83" y="83" width="179" height="176" fill="url(#ideas-sky)"/><g id="ideas-sun" opacity="0"><circle id="ideas-sun-halo" cx="219" cy="112" r="24" fill="#e5bf8c" opacity=".12" stroke="none"/><circle id="ideas-sun-disc" cx="219" cy="112" r="14" fill="#e5bf8c" stroke="none"/></g><g id="ideas-moon"><circle cx="219" cy="112" r="24" fill="#c2c4ab" opacity=".05" stroke="none"/><circle id="ideas-disc" cx="219" cy="112" r="17" fill="#e4d0a9" stroke="none"/></g><g id="ideas-stars" fill="#d9d1b7" stroke="none"><circle cx="103" cy="108" r="1"/><circle cx="141" cy="125" r="1"/><circle cx="195" cy="95" r=".8"/><circle cx="245" cy="153" r=".8"/></g><path id="ideas-far" d="M83 214l40-52 41 35 45-50 53 60v52H83Z" fill="#3b493d" stroke="none"/><path id="ideas-near" d="M83 236l50-36 42 25 44-31 43 27v38H83Z" fill="#202e26" stroke="none"/><path d="M172 83v176M83 171h179" stroke-width="4"/><rect x="66" y="265" width="213" height="9" rx="2" fill="#64513b"/></g>
<g id="portrait-board-source" class="idea-board-art"><rect x="328" y="53" width="411" height="203" rx="4" fill="#4c3e2e" stroke="#806b4e"/><rect x="336" y="61" width="395" height="187" rx="2" fill="#9c947f"/><rect x="340" y="65" width="387" height="179" fill="#bcb49e"/><text id="board-heading" x="354" y="88" fill="#5f5747" font-family="Georgia" font-style="italic" font-size="13">Things on my mind.</text>
<g id="live-sticky-art"></g><path d="M355 219q50 8 110-2m95 5q45-6 93 0" stroke="#89816e" stroke-width="1.2"/></g>
<rect x="299" y="303" width="466" height="16" rx="3" fill="url(#ideas-wood)" stroke="#897254"/><rect x="312" y="319" width="440" height="8" fill="#30271d"/><path d="M318 327l-5 78h12l7-78M733 327l6 78h12l-4-78" fill="#53412e" stroke="#6b553c"/>
<g id="portrait-drawer-source" class="idea-drawer-art"><rect x="622" y="326" width="112" height="69" rx="2" fill="#3d3023" stroke="#66533b"/><rect x="627" y="331" width="102" height="27" rx="2" fill="#50402e"/><rect x="627" y="362" width="102" height="27" rx="2" fill="#50402e"/><path d="M667 344h23m-23 32h23" stroke="#b19a75" stroke-width="3" stroke-linecap="round"/></g>
<g id="portrait-journal-source" class="idea-journal-art" transform="rotate(-4 491 288)"><path id="journal-cover-art" d="M401 274q45-10 91 4 43-14 90-4v28q-43-9-90 5-43-12-91-5Z" fill="#7d684a"/><path d="M402 269q44-9 90 5 43-14 89-5v29q-44-9-89 5-44-12-90-5Z" fill="#d8caab" stroke="#a79573"/><path d="M492 274v29M411 278l70 6m-70 2 62 5m30-7 68-6m-68 13 57-5" stroke="#988867" stroke-width="1"/><path d="M492 302v10" stroke="#9b5b4d" stroke-width="2"/></g><path d="M581 300l40-23" stroke="#b8a480" stroke-width="4" stroke-linecap="round"/><path d="M581 300l-5 3" stroke="#4f4233" stroke-width="3"/>
<g id="portrait-lamp-source"><path d="M340 302v-66q0-18 19-18h22" stroke="#907650" stroke-width="5"/><path d="M365 220q17-30 37 0l10 21h-57Z" fill="#c3a779" stroke="#dfc59b"/><ellipse id="lamp-bulb" cx="384" cy="240" rx="29" ry="4" fill="#ebd4a8"/><ellipse cx="340" cy="301" rx="24" ry="4" fill="#9c835a"/><path id="ideas-beam" d="M356 241l-30 62h147l-62-62Z" fill="#cdb17d" opacity=".08"/></g>
<rect x="666" y="274" width="28" height="28" rx="4" fill="#77836a" stroke="#98a185"/><path d="M693 279q17-2 12 10t-12 6" stroke="#77836a" stroke-width="4"/><path class="steam" d="M674 267q-7-8 0-16t0-14m9 27q5-9 0-14" stroke="#beb5a0" opacity=".3"/>
<g><rect x="464" y="340" width="96" height="45" rx="16" fill="#405039" stroke="#758064"/><path d="M478 380l-8 44m76-44 9 44" stroke="#746045" stroke-width="5"/><rect x="466" y="382" width="94" height="9" rx="4" fill="#626c4d"/><path d="M485 348v28m18-28v28m18-28v28m18-28v28" stroke="#718065" stroke-opacity=".5"/></g>
<g id="portrait-poster-source" class="personal-poster"><rect x="796" y="91" width="98" height="128" rx="2" fill="#5d4c35" stroke="#8b7452"/><rect x="803" y="98" width="84" height="114" fill="#bcb091"/><rect x="808" y="104" width="74" height="78" fill="#3c4d41"/><circle cx="861" cy="123" r="12" fill="#d4bf93"/><path d="M808 169l23-34 22 29 29-30v48h-74Z" fill="#6e7b5e"/><text x="845" y="199" text-anchor="middle" font-family="Georgia" font-size="11" font-style="italic" fill="#514a3a">Slow down.</text><image id="personal-artwork" x="808" y="104" width="74" height="103" preserveAspectRatio="xMidYMid slice" display="none"/><rect id="personal-quote-paper" x="808" y="104" width="74" height="103" fill="#d5c8a9" display="none"/><text id="personal-quote-art" x="845" y="133" text-anchor="middle" font-family="Georgia" font-style="italic" font-size="10" fill="#534b39" display="none"/></g>
<g stroke="#778366" stroke-width="1"><path d="M877 400q4-50 0-91" stroke-width="2"/><path d="M877 357q-48-8-44-40 29 2 44 40m0-20q-4-48 17-59 18 30-17 59m0 30q42-46 61-28-15 25-61 28" fill="#546649"/><path d="M854 376h49l-7 26h-35z" fill="#3a4031" stroke="#666d50"/></g>
<g transform="translate(244 416)"><ellipse cx="0" cy="8" rx="32" ry="5" fill="#171710"/><g class="cat"><ellipse cx="5" cy="-3" rx="26" ry="15" fill="#938067" stroke="#b09b7e"/><circle cx="-18" cy="1" r="12" fill="#a18b70"/><path d="M-28-4l-2-13 12 9m3-2 8-8 1 15" fill="#a18b70"/><path d="M-23 2q3 3 6 0M17 4q15 7 15-5" stroke="#64513d" stroke-width="2" stroke-linecap="round"/></g></g><g id="portrait-keepsake-source"><rect x="85" y="328" width="175" height="9" rx="2" fill="#5d4934" stroke="#7e6447"/><path d="M103 337v12m137-12v12" stroke="#5c4833" stroke-width="4"/><rect x="97" y="314" width="69" height="14" rx="2" fill="#53634b" stroke="#7a8266"/><path d="M104 317h57m-57 8h57" stroke="#a2a58a" opacity=".4"/><rect x="105" y="302" width="63" height="12" rx="2" fill="#9c8665"/><path d="M111 305h51" stroke="#c2ad88"/><g id="keepsake-art"></g></g><g transform="translate(506 339)"><path d="M-38 7q5-10 15-7l19 4 18-4q13-3 20 7v29H-38Z" fill="#9c8f73" opacity=".28"/><path d="M-29 6v25m7-26v25m7-24v25" stroke="#b7a58a" opacity=".24"/></g></svg>`;

export function ideas() {
  const shell = el("div", "ideas-shell");
  shell.id = "ideas-room";
  const intro = el("div", "archive-intro");
  intro.append(el("h1", "", "Ideas."), el("p", "", "A little space to think."));

  const room = el("div", "ideas-room");
  room.innerHTML = IDEAS_ROOM_SVG;

  const hotspotSpecs = [
    ["board-hotspot", "board", "Open thought board", "Thought board"],
    ["journal-hotspot", "journal", "Open daily journal", "Daily journal"],
    ["drawer-hotspot", "drawer", "Open journal and discoveries drawer", "Open drawer"],
    ["poster-hotspot", "poster", "Customize wall art", "Make this wall yours"],
    ["keepsake-hotspot", "keepsake", "Choose a keepsake", "Choose a keepsake"],
  ];
  for (const [cls, mode, aria, label] of hotspotSpecs) {
    const btn = el("button", `object-hotspot ${cls}`);
    btn.type = "button";
    btn.setAttribute("aria-label", aria);
    btn.dataset.idea = mode;
    btn.append(el("span", "", label));
    room.append(btn);
  }

  const portraitIdeas = el("div", "portrait-ideas");
  portraitIdeas.innerHTML = `<svg aria-hidden="true" fill="none" viewBox="0 0 360 510"><defs><linearGradient id="pi-wall" x2="0" y2="1"><stop stop-color="#171611"/><stop offset="1" stop-color="#0d0d0a"/></linearGradient><linearGradient id="pi-floor" x2="0" y2="1"><stop stop-color="#252019"/><stop offset="1" stop-color="#0d0c09"/></linearGradient><linearGradient id="pi-wood" x2="0" y2="1"><stop stop-color="#6f5c43"/><stop offset="1" stop-color="#382e23"/></linearGradient></defs><rect fill="url(#pi-wall)" height="501" rx="17" stroke="#342c22" width="352" x="4" y="4"/><path d="M5 451H355V489Q355 505 339 505H21Q5 505 5 489Z" fill="url(#pi-floor)"/><path d="M5 451H355M5 473H355M87 451 60 505M180 451v54m92-54 30 54" stroke="#493a29"/><use href="#portrait-window-source" transform="translate(19 21) scale(.56) translate(-75 -75)"/><use href="#portrait-poster-source" transform="translate(241 17) scale(.75) translate(-796 -91)"/><use href="#portrait-keepsake-source" transform="translate(150 76) scale(.43) translate(-85 -290)"/><use href="#portrait-board-source" transform="translate(24 145) scale(.76) translate(-328 -53)"/><rect fill="url(#pi-wood)" height="14" rx="4" stroke="#967b55" width="328" x="16" y="343"/><path d="M26 357v94m308-94v94" stroke="#796043" stroke-width="8"/><use href="#portrait-journal-source" transform="translate(114 306) scale(.94) translate(-401 -269)"/><use href="#portrait-lamp-source" transform="translate(25 287) scale(.65) translate(-339 -190)"/><use href="#portrait-drawer-source" transform="translate(246 359) scale(.8) translate(-622 -326)"/><ellipse cx="180" cy="475" fill="#302d23" rx="126" ry="18" stroke="#5f543d"/><rect fill="#42513c" height="36" rx="12" stroke="#718063" width="79" x="126" y="399"/><rect fill="#778063" height="9" rx="4" width="85" x="123" y="435"/><path d="M136 444v31m60-31v31" stroke="#79654b" stroke-width="5"/><g transform="translate(73 470)"><ellipse cx="0" cy="5" fill="#a59173" rx="31" ry="12"/><circle cx="-21" cy="4" fill="#b5a080" r="9"/><path d="m-28-1-1-11 9 7 7-7v12" fill="#b5a080"/><path d="M-24 4q3 3 6 0m26 2q14 5 14-4" fill="none" stroke="#66503e" stroke-width="2"/></g></svg><button aria-label="Open thought board" class="portrait-idea-target pi-board" data-idea="board" type="button"></button><button aria-label="Open daily journal" class="portrait-idea-target pi-journal" data-idea="journal" type="button"></button><button aria-label="Open drawer" class="portrait-idea-target pi-drawer" data-idea="drawer" type="button"></button><button aria-label="Customize wall art" class="portrait-idea-target pi-poster" data-idea="poster" type="button"></button><button aria-label="Choose keepsake" class="portrait-idea-target pi-keepsake" data-idea="keepsake" type="button"></button>`;
  room.append(portraitIdeas);

  const mobileBar = el("div", "ideas-mobile");
  for (const [mode, label] of [
    ["board", "Thought board ↗"],
    ["journal", "Daily journal ↗"],
    ["drawer", "Open drawer ↗"],
    ["poster", "Wall art ↗"],
    ["keepsake", "Keepsake ↗"],
  ]) {
    const btn = el("button", "", label);
    btn.type = "button";
    btn.dataset.idea = mode;
    mobileBar.append(btn);
  }

  const footnote = el("p", "ideas-footnote");
  footnote.append("A familiar place, made yours. ");
  const personalBtn = el("button", "link", "Personal touches →");
  personalBtn.type = "button";
  personalBtn.dataset.idea = "personal";
  footnote.append(personalBtn);

  const dialog = el("dialog", "notebook");
  dialog.id = "ideas-dialog";
  dialog.setAttribute("aria-labelledby", "ideas-dialog-title");
  dialog.innerHTML = `<div class="dialoghead"><div><h2 id="ideas-dialog-title"></h2><p id="ideas-dialog-sub"></p></div><button id="ideas-close" class="close" type="button" aria-label="Close ideas window">×</button></div><div id="ideas-dialog-content"></div>`;

  shell.append(intro, room, mobileBar, footnote, dialog);
  page.replaceChildren(shell);
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    shell.animate(
      [
        { opacity: 0, transform: "translateX(28px)" },
        { opacity: 1, transform: "none" },
      ],
      { duration: 340, easing: "cubic-bezier(.22,.75,.22,1)", fill: "both" },
    );
  }

  let store = { journals: {}, notes: [], discoveries: [] };
  try {
    const parsed = JSON.parse(localStorage.getItem(storageKey("curiosity.house.v1")) || "null");
    if (parsed && parsed.journals && Array.isArray(parsed.notes) && Array.isArray(parsed.discoveries)) {
      store = parsed;
    }
  } catch {
    // Keep empty local store when storage is unavailable.
  }
  const persist = () => {
    try {
      localStorage.setItem(storageKey("curiosity.house.v1"), JSON.stringify(store));
      return "Saved in this browser.";
    } catch {
      return "Saved for this session; browser storage unavailable.";
    }
  };

  let backendSaved = [];
  api("/api/ideas")
    .then(({ items }) => { backendSaved = items || []; })
    .catch(() => { backendSaved = []; });

  const localDay = () => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  };
  const noteColors = ["#d7c68f", "#acb396", "#cbb09d", "#d6cdb7"];
  const coverColors = ["#7d684a", "#58684d", "#786058", "#455b61"];
  const defaults = { name: "", cover: 0, keepsake: "camera", art: "", quote: "", artMode: "original", journalMode: "free" };
  const personal = Object.assign({}, defaults, store.personal || {});
  delete personal.lamp;
  store.personal = personal;
  store.notes = store.notes
    .map((n, i) => (typeof n === "string" ? { text: n, color: i % 4 } : n))
    .filter((n) => n && typeof n.text === "string");

  const svgNS = "http://www.w3.org/2000/svg";
  const svgEl = (tag, attrs = {}, text = "") => {
    const n = document.createElementNS(svgNS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text) n.textContent = text;
    return n;
  };
  const wordsWrap = (text, max = 12, lines = 4) => {
    let out = [];
    let line = "";
    for (const word of String(text).trim().split(/\s+/)) {
      if (!word) continue;
      const w = word.length > max ? word.slice(0, max - 1) + "…" : word;
      if (line && line.length + 1 + w.length > max) {
        out.push(line);
        line = w;
      } else {
        line += (line ? " " : "") + w;
      }
    }
    if (line) out.push(line);
    if (out.length > lines) {
      out = out.slice(0, lines);
      out[lines - 1] = out[lines - 1].slice(0, max - 1) + "…";
    }
    return out;
  };
  const keepsakes = {
    camera: '<rect x="180" y="303" width="51" height="24" rx="4" fill="#62675a" stroke="#9b987f"/><rect x="188" y="297" width="15" height="7" rx="2" fill="#85795f"/><circle cx="205" cy="315" r="10" fill="#292e26" stroke="#b3aa91"/><circle cx="205" cy="315" r="5" fill="#47554b"/>',
    figure: '<ellipse cx="207" cy="325" rx="19" ry="3" fill="#514534"/><rect x="194" y="300" width="26" height="24" rx="8" fill="#a4987b"/><circle cx="207" cy="294" r="12" fill="#c1b28d"/><path d="M195 291l2-11 9 6 10-6 3 11" fill="#c1b28d"/><path d="M200 295h1m12 0h1" stroke="#4e4737" stroke-width="2" stroke-linecap="round"/>',
    console: '<rect x="185" y="291" width="43" height="36" rx="5" fill="#a6a18c" stroke="#c5bda0"/><rect x="190" y="296" width="33" height="15" rx="2" fill="#495744"/><path d="M194 318h10m-5-5v10" stroke="#4f5146" stroke-width="3"/><circle cx="216" cy="318" r="3" fill="#946e62"/>',
    none: "",
  };

  function applyPersonal() {
    const headingNode = document.getElementById("board-heading");
    if (headingNode) headingNode.textContent = personal.name ? personal.name.slice(0, 32) : "Things on my mind.";
    const art = document.getElementById("live-sticky-art");
    if (art) {
      art.replaceChildren();
      const positions = [[355, 109, -4], [446, 114, 3], [540, 106, -2], [632, 116, 4]];
      const items = store.notes.slice(0, 4);
      items.forEach((n, i) => {
        const [x, y, a] = positions[i];
        const g = svgEl("g", { transform: `rotate(${a} ${x + 36} ${y + 41})` });
        g.append(
          svgEl("rect", { x: x + 2, y: y + 4, width: 73, height: 83, fill: "#665d49", opacity: ".2" }),
          svgEl("rect", { x, y, width: 73, height: 83, fill: noteColors[n.color] || noteColors[0] }),
          svgEl("rect", { x: x + 27, y: y - 4, width: 20, height: 9, fill: "#e4ddc5", opacity: ".7" }),
        );
        wordsWrap(n.text, 12, 5).forEach((line, j) => {
          g.append(svgEl("text", { x: x + 7, y: y + 17 + j * 12, fill: "#514b3f", "font-family": "Georgia", "font-size": 10 }, line));
        });
        art.append(g);
      });
      if (!items.length) {
        const g = svgEl("g", { transform: "rotate(-3 394 152)" });
        g.append(
          svgEl("rect", { x: 358, y: 110, width: 75, height: 83, fill: noteColors[0] }),
          svgEl("rect", { x: 385, y: 106, width: 20, height: 8, fill: "#e4ddc5", opacity: ".7" }),
          svgEl("text", { x: 395, y: 146, "text-anchor": "middle", fill: "#655d49", "font-size": 18 }, "+"),
          svgEl("text", { x: 395, y: 164, "text-anchor": "middle", fill: "#655d49", "font-family": "Georgia", "font-size": 10 }, "A little thought"),
        );
        art.append(g);
      }
      if (store.notes.length > 4) {
        art.append(svgEl("text", { x: 705, y: 232, "text-anchor": "end", fill: "#5f5747", "font-size": 10 }, `+${store.notes.length - 4} more`));
      }
    }
    document.getElementById("journal-cover-art")?.setAttribute("fill", coverColors[personal.cover] || coverColors[0]);

    const im = document.getElementById("personal-artwork");
    const paper = document.getElementById("personal-quote-paper");
    const quote = document.getElementById("personal-quote-art");
    if (im && paper && quote) {
      const imageOK = personal.artMode === "image" && /^data:image\/(webp|jpeg|png);base64,/.test(personal.art);
      im.setAttribute("display", imageOK ? "inline" : "none");
      if (imageOK) im.setAttribute("href", personal.art);
      else im.removeAttribute("href");
      const isQuote = personal.artMode === "quote" && personal.quote;
      paper.setAttribute("display", isQuote ? "inline" : "none");
      quote.setAttribute("display", isQuote ? "inline" : "none");
      quote.replaceChildren();
      if (isQuote) {
        wordsWrap(personal.quote, 13, 6).forEach((t, i) => quote.append(svgEl("tspan", { x: 845, y: 128 + i * 12 }, t)));
      }
    }
    const keepsakeArt = document.getElementById("keepsake-art");
    if (keepsakeArt) keepsakeArt.innerHTML = keepsakes[personal.keepsake] ?? keepsakes.camera;
  }

  const savePersonal = () => {
    applyPersonal();
    return persist();
  };

  let toastTimer;
  function roomToast(text) {
    let n = document.querySelector(".room-toast");
    if (!n) {
      n = el("div", "room-toast");
      n.setAttribute("role", "status");
      document.body.append(n);
    }
    n.textContent = text;
    n.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { n.hidden = true; }, 2200);
  }

  function btn(text, fn, cls = "personal-choice") {
    const b = el("button", cls, text);
    b.type = "button";
    b.onclick = fn;
    return b;
  }

  function choices(values, active, change, colors = null) {
    const row = el("div", "personal-controls");
    values.forEach((name, i) => {
      const b = btn(colors ? "" : name, () => {
        change(i);
        [...row.children].forEach((x, j) => x.setAttribute("aria-pressed", String(i === j)));
      }, colors ? "swatch" : "personal-choice");
      if (colors) {
        b.style.backgroundColor = colors[i];
        b.setAttribute("aria-label", name);
        b.title = name;
      }
      b.setAttribute("aria-pressed", String(i === active));
      row.append(b);
    });
    return row;
  }

  let artRevision = 0;
  async function uploadArt(file) {
    const rev = ++artRevision;
    if (!file || !["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 10 * 1024 * 1024) {
      throw Error("Choose JPG, PNG or WebP under 10 MB.");
    }
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      if (!img.naturalWidth || img.naturalWidth * img.naturalHeight > 40000000) {
        throw Error("Image is too large.");
      }
      const scale = Math.min(1, 720 / Math.max(img.naturalWidth, img.naturalHeight));
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(img.naturalWidth * scale));
      c.height = Math.max(1, Math.round(img.naturalHeight * scale));
      const ctx2d = c.getContext("2d");
      ctx2d.fillStyle = "#bcb091";
      ctx2d.fillRect(0, 0, c.width, c.height);
      ctx2d.drawImage(img, 0, 0, c.width, c.height);
      if (rev !== artRevision) return null;
      personal.art = c.toDataURL("image/webp", 0.82);
      personal.artMode = "image";
      return savePersonal();
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  function openIdea(mode, edit = -1, day = localDay()) {
    const box = document.getElementById("ideas-dialog-content");
    box.replaceChildren();
    const headings = {
      journal: ["Dear today.", day],
      board: ["Little thoughts.", "A place for unfinished thoughts."],
      drawer: ["Inside the drawer.", "Previous entries and saved discoveries."],
      poster: ["Your wall.", "A photograph, a print or a few words that matter."],
      keepsake: ["A small keepsake.", "Something familiar on the shelf."],
      personal: ["Make it yours.", "Small changes, the same quiet room."],
    };
    document.getElementById("ideas-dialog-title").textContent = headings[mode][0];
    document.getElementById("ideas-dialog-sub").textContent = headings[mode][1];

    if (mode === "journal") {
      const form = el("form", "note-form");
      const header = el("div", "journal-header");
      const dates = el("input");
      dates.type = "date";
      dates.value = day;
      dates.setAttribute("aria-label", "Journal date");
      header.append(dates, choices(["Free writing", "Guided reflection"], personal.journalMode === "free" ? 0 : 1, (i) => {
        personal.journalMode = i ? "guided" : "free";
        store.journals[day] = readFields();
        savePersonal();
        openIdea("journal", -1, day);
      }));
      form.append(header);
      const fields = {};
      const saved = store.journals[day] || {};
      function readFields() {
        return { ...saved, ...Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, v.value])) };
      }
      const list = personal.journalMode === "free"
        ? [["free", "Whatever is on your mind."]]
        : [["today", "What did I do today?"], ["thought", "What’s on my mind?"], ["tomorrow", "What do I want to do tomorrow?"]];
      for (const [k, t] of list) {
        const l = el("label", "", t);
        const ta = el("textarea");
        ta.rows = k === "free" ? 8 : 3;
        ta.value = saved[k] || "";
        ta.placeholder = "Write freely…";
        fields[k] = ta;
        l.append(ta);
        form.append(l);
      }
      const cover = el("div", "personal-row");
      cover.append(el("strong", "", "Notebook cover"), choices(["Walnut", "Moss", "Rosewood", "Slate"], personal.cover, (i) => {
        personal.cover = i;
        savePersonal();
      }, coverColors));
      form.append(cover);
      const saveBtn = el("button", "btn", "Keep this page");
      const ideaStatus = el("p", "idea-status");
      ideaStatus.setAttribute("role", "status");
      form.append(saveBtn, ideaStatus);
      const savePage = () => {
        store.journals[day] = readFields();
        ideaStatus.textContent = persist();
      };
      form.onsubmit = (e) => { e.preventDefault(); savePage(); };
      dates.onchange = () => { savePage(); openIdea("journal", -1, dates.value || localDay()); };
      box.append(form);
    } else if (mode === "board") {
      const grid = el("div", "paper-grid");
      store.notes.forEach((n, i) => {
        const b = btn(n.text, () => openIdea("board", i), "paper-note");
        b.style.background = noteColors[n.color] || noteColors[0];
        grid.append(b);
      });
      if (!store.notes.length) box.append(el("p", "", "Nothing pinned yet. Leave a little thought."));
      box.append(grid);
      const form = el("form", "note-form");
      const ta = el("textarea");
      ta.placeholder = "Something on your mind…";
      ta.setAttribute("aria-label", "Sticky note text");
      ta.maxLength = 1000;
      ta.value = edit >= 0 ? store.notes[edit].text : "";
      ta.required = true;
      let color = edit >= 0 ? store.notes[edit].color : 0;
      form.append(ta, choices(["Parchment", "Sage", "Dusty rose", "Linen"], color, (i) => { color = i; }, noteColors));
      form.append(el("button", "btn", edit >= 0 ? "Update note" : "Pin a note"));
      if (edit >= 0) {
        form.append(btn("Remove note", () => {
          store.notes.splice(edit, 1);
          savePersonal();
          openIdea("board");
        }, "link"));
      }
      form.onsubmit = (e) => {
        e.preventDefault();
        if (!ta.value.trim()) return;
        const note = { text: ta.value.trim(), color };
        if (edit >= 0) store.notes[edit] = note;
        else store.notes.unshift(note);
        savePersonal();
        openIdea("board");
      };
      box.append(form);
    } else if (mode === "drawer") {
      box.append(el("h3", "", "Journal pages"));
      const days = Object.keys(store.journals).sort().reverse();
      if (!days.length) box.append(el("p", "", "No journal entries yet."));
      days.forEach((d) => {
        const b = btn(d, () => openIdea("journal", -1, d), "btn");
        b.style.margin = "7px";
        box.append(b);
      });

      box.append(el("h3", "", "Saved discoveries & remarks"));
      const remarkForm = el("form", "note-form");
      const remarkTitle = el("input");
      remarkTitle.placeholder = "Remark title (optional)…";
      remarkTitle.setAttribute("aria-label", "Remark title");
      remarkTitle.maxLength = 120;
      const remarkBody = el("textarea");
      remarkBody.placeholder = "Save a personal remark or discovery…";
      remarkBody.setAttribute("aria-label", "Personal remark");
      remarkBody.maxLength = 2000;
      remarkBody.required = true;
      const remarkStatus = el("p", "idea-status");
      remarkStatus.setAttribute("role", "status");
      remarkForm.append(remarkTitle, remarkBody, el("button", "btn", "Save remark"), remarkStatus);
      remarkForm.onsubmit = async (e) => {
        e.preventDefault();
        const summary = remarkBody.value.trim();
        if (!summary) return;
        remarkStatus.textContent = "Saving…";
        try {
          await api("/api/ideas", { prompt: remarkTitle.value.trim() || "Personal remark", summary });
          await loadBackendIdeas();
          openIdea("drawer");
        } catch (err) {
          remarkStatus.textContent = err.message;
        }
      };
      box.append(remarkForm);
      const inquiries = readSession("reelmind.inquiries", []).map((item) => ({
        title: item.prompt,
        body: item.summary,
        sources: [],
      }));
      const combined = [...backendSaved, ...inquiries];
      if (!combined.length && !store.discoveries.length) {
        box.append(el("p", "", "Keep a reel from Observatory to find it here."));
      }
      for (const item of combined) {
        const r = el("div", "journal-record");
        r.append(el("strong", "", item.title || "Personal remark"), el("p", "", item.body || ""));
        for (const href of (item.sources || [])) {
          const sourceLink = original(href);
          if (sourceLink) r.append(sourceLink);
        }
        box.append(r);
      }
      store.discoveries.forEach((d) => {
        const r = el("div", "journal-record");
        r.append(el("strong", "", d.title), el("p", "", d.text));
        box.append(r);
      });
    } else if (mode === "poster") {
      const form = el("form", "note-form");
      const pStatus = el("p", "personal-status");
      pStatus.setAttribute("role", "status");
      if (personal.artMode === "image" && /^data:image\//.test(personal.art)) {
        const image = el("img", "personal-art-preview");
        image.src = personal.art;
        image.alt = "Current wall artwork";
        form.append(image);
      }
      const pick = el("input");
      pick.type = "file";
      pick.accept = "image/jpeg,image/png,image/webp";
      pick.setAttribute("aria-label", "Upload wall artwork");
      const uploadLabel = el("label", "", "Choose a personal image");
      uploadLabel.append(pick);
      form.append(uploadLabel);
      pick.onchange = async () => {
        const f = pick.files[0];
        if (!f) return;
        pStatus.textContent = "Preparing image…";
        try {
          const msg = await uploadArt(f);
          if (msg) { openIdea("poster"); roomToast(msg); }
        } catch (e) { pStatus.textContent = e.message; }
      };
      const l = el("label", "", "Or write a favourite quote");
      const ta = el("textarea");
      ta.maxLength = 140;
      ta.rows = 3;
      ta.value = personal.quote;
      ta.placeholder = "A line worth keeping…";
      l.append(ta);
      form.append(
        l,
        btn("Use this quote", () => {
          if (!ta.value.trim()) { pStatus.textContent = "Write a quote first."; return; }
          artRevision++;
          personal.quote = ta.value.trim();
          personal.artMode = "quote";
          pStatus.textContent = savePersonal();
          dialog.close();
          roomToast("Quote placed on your wall.");
        }),
        btn("Restore original print", () => {
          artRevision++;
          personal.artMode = "original";
          personal.art = "";
          personal.quote = "";
          savePersonal();
          dialog.close();
          roomToast("Original print restored.");
        }),
        pStatus,
      );
      box.append(form);
    } else if (mode === "keepsake") {
      const vals = ["camera", "figure", "console", "none"];
      box.append(choices(["Film camera", "Little figurine", "Pocket console", "Empty shelf"], Math.max(0, vals.indexOf(personal.keepsake)), (i) => {
        personal.keepsake = vals[i];
        savePersonal();
        roomToast("Shelf updated.");
      }));
      box.append(el("p", "personal-status", "Changes appear in your room immediately."));
    } else {
      const form = el("form", "note-form");
      const label = el("label", "", "Name for your thought board (optional)");
      const name = el("input");
      name.maxLength = 32;
      name.placeholder = "Things on my mind.";
      name.value = personal.name;
      label.append(name);
      form.append(label, el("button", "btn", "Keep this name"));
      form.onsubmit = (e) => {
        e.preventDefault();
        personal.name = name.value.trim();
        roomToast(savePersonal());
        dialog.close();
      };
      box.append(form);
      const rowEl = el("div", "personal-row");
      rowEl.append(
        el("strong", "", "Decorate your room"),
        btn("Wall artwork", () => openIdea("poster")),
        btn("Desk keepsake", () => openIdea("keepsake")),
        btn("Notebook cover", () => openIdea("journal")),
      );
      box.append(rowEl);
    }
    if (!dialog.open) dialog.showModal();
  }

  shell.querySelectorAll("[data-idea]").forEach((b) => b.addEventListener("click", () => openIdea(b.dataset.idea)));
  document.getElementById("ideas-close")?.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });

  setAskContext({
    key: "ideas",
    label: "Personal notes & discoveries",
    scope: "ideas",
    placeholder: "Ask about your notes…",
    suggestion: "Summarize my notes",
    onResult: (result) => {
      if (result?.saved) {
        backendSaved = [result.saved, ...backendSaved.filter((item) => item.id !== result.saved.id)];
      }
    },
  });

  applyPersonal();
  mountLivingWindow({
    skyTopId: "ideas-top",
    skyBottomId: "ideas-bottom",
    farHillsId: "ideas-far",
    nearHillsId: "ideas-near",
    sunGroupId: "ideas-sun",
    sunDiscId: "ideas-sun-disc",
    sunHaloId: "ideas-sun-halo",
    moonGroupId: "ideas-moon",
    starsGroupId: "ideas-stars",
    lampGlowId: "personal-glow",
    lampGlowScale: 1,
    lampBeamId: "ideas-beam",
    lampBeamScale: 0.12,
    lampBulbId: "lamp-bulb",
    lampBulbLit: "#ebd4a8",
    sunBounds: { xMin: 83, xMax: 262, yMin: 83, yMax: 259 },
  });
}


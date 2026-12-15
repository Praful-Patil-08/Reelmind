import { mountLivingWindow } from "./living-window.js";
import { setAskContext } from "./study-ask.js";
import { accountKey, action, api, el, filterBar, heading, link, number, original, page, query, readSession, reelRow, row, setBackHandler, status } from "./study-common.js";
import { captureRetrieved } from "./study-prompt.js";

function archiveTabs(active) {
  const nav = el("nav", "subnav");
  nav.setAttribute("aria-label", "Archive");
  for (const [label, href] of [["All saved reels", "/archive?view=reels"], ["Collections", "/archive/collections"]]) {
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

const SHELF_SLOTS = [
  {
    x: "4.8%", y: "27.956989247311824%", w: "20.2%", h: "24.3%",
    match: /shayari|poetry|quote|pickup|line|book|read/i,
    art: `<svg viewBox="0 0 190 92" aria-hidden="true"><g stroke="#a18a6c" stroke-width="1"><rect x="26" y="19" width="20" height="68" rx="2" fill="#68513e"/><rect x="48" y="12" width="24" height="75" rx="2" fill="#88765b"/><rect x="75" y="25" width="15" height="62" rx="2" fill="#4e5d49"/><path d="M30 29h12m-12 47h12M52 23h16m-16 51h16M79 34h7" opacity=".6"/><g transform="rotate(-8 124 53)"><rect x="100" y="28" width="53" height="58" rx="2" fill="#bdab89"/><path d="M111 42h29m-29 8h22m-22 8h27m-27 8h18" stroke="#79664c"/><path d="M115 77q12-17 25-18" stroke="#876750" fill="none"/></g></g></svg>`,
  },
  {
    x: "25.3%", y: "27.956989247311824%", w: "20.2%", h: "24.3%",
    match: /\bds\b|dsa|code|coding|question|algo|java/i,
    art: `<svg viewBox="0 0 190 92" aria-hidden="true"><g stroke="#849278" stroke-width="1"><rect x="21" y="25" width="18" height="62" rx="2" fill="#505f4c"/><rect x="41" y="14" width="21" height="73" rx="2" fill="#68765e"/><rect x="65" y="20" width="17" height="67" rx="2" fill="#444f41"/><path d="M25 34h10m10-10h13m11 6h9"/><rect x="101" y="23" width="65" height="60" rx="5" fill="#1d2922" stroke="#79886f"/><path d="M133 37v10m-17 9v-9h34v9m-34 9v6m34-6v6" fill="none"/><g fill="#adba99"><circle cx="133" cy="34" r="4"/><circle cx="116" cy="59" r="4"/><circle cx="150" cy="59" r="4"/><circle cx="116" cy="75" r="3"/><circle cx="150" cy="75" r="3"/></g><path d="M106 86h56" stroke="#9e9279" stroke-width="4"/></g></svg>`,
  },
  {
    x: "45.7%", y: "27.956989247311824%", w: "20.2%", h: "24.3%",
    match: /interview|career|job|prep|resume/i,
    art: `<svg viewBox="0 0 190 92" aria-hidden="true"><g stroke="#9b8466" stroke-width="1"><rect x="22" y="37" width="69" height="50" rx="4" fill="#6a533c"/><path d="M42 37v-9h29v9M22 55q34 14 69 0" fill="none"/><rect x="52" y="55" width="10" height="9" rx="1" fill="#b9a17a"/><g transform="rotate(5 132 51)"><rect x="104" y="13" width="50" height="74" rx="2" fill="#b9a784"/><rect x="118" y="9" width="23" height="10" rx="2" fill="#5a5142"/><path d="M113 31h5v5h-5zm0 13h5v5h-5zm0 13h5v5h-5zM124 33h21m-21 13h17m-17 13h20m-32 13h30" stroke="#74654f" fill="none"/></g></g></svg>`,
  },
  {
    x: "4.8%", y: "54.19354838709677%", w: "20.2%", h: "24.3%",
    match: /system|arch|backend|network|infra/i,
    art: `<svg viewBox="0 0 190 92" aria-hidden="true"><g stroke="#86958b" stroke-width="1"><rect x="26" y="43" width="54" height="44" rx="2" fill="#52635b"/><rect x="41" y="22" width="50" height="42" rx="2" fill="#6f7a6b"/><rect x="57" y="7" width="48" height="37" rx="2" fill="#929881"/><path d="M34 76h36M47 52h31M63 33h32" stroke="#aeb49c"/><rect x="120" y="14" width="42" height="17" rx="2" fill="#2d3a35"/><rect x="113" y="59" width="22" height="22" rx="2" fill="#374b43"/><rect x="148" y="59" width="22" height="22" rx="2" fill="#374b43"/><path d="M141 31v14m-17 14V45h35v14" fill="none"/></g></svg>`,
  },
  {
    x: "25.3%", y: "54.19354838709677%", w: "20.2%", h: "24.3%",
    match: /\bai\b|agent|llm|ml|tech/i,
    art: `<svg viewBox="0 0 190 92" aria-hidden="true"><g stroke="#89937a" stroke-width="1"><rect x="20" y="26" width="15" height="61" rx="2" fill="#4d5d47"/><rect x="38" y="17" width="22" height="70" rx="2" fill="#717d61"/><rect x="64" y="32" width="13" height="55" rx="2" fill="#9a8f6d"/><rect x="101" y="20" width="60" height="60" rx="3" fill="#253027"/><rect x="116" y="35" width="30" height="30" rx="4" fill="#53644d"/><path d="M111 28v7m10-7v7m10-7v7m10-7v7m10-7v7M111 65v7m10-7v7m10-7v7m10-7v7m10-7v7M108 40h8m-8 10h8m-8 10h8m30-20h8m-8 10h8m-8 10h8"/><path d="m124 51 6 6 9-14" fill="none" stroke="#c1c9a9" stroke-width="2"/><path d="M106 86h50" stroke-width="4"/></g></svg>`,
  },
  {
    x: "45.7%", y: "54.19354838709677%", w: "20.2%", h: "24.3%",
    match: /personal|website|design|ui|photo|travel|life/i,
    art: `<svg viewBox="0 0 190 92" aria-hidden="true"><g stroke="#a38b76" stroke-width="1"><g transform="rotate(-8 55 50)"><rect x="26" y="12" width="58" height="74" rx="2" fill="#b3a58c"/><rect x="32" y="18" width="46" height="49" fill="#41574f"/><circle cx="64" cy="30" r="8" fill="#cec4a1" stroke="none"/><path d="m32 58 17-21 13 15 16-14v29H32" fill="#6b7c66" stroke="none"/></g><rect x="101" y="42" width="66" height="42" rx="5" fill="#3d433a"/><rect x="109" y="35" width="21" height="9" rx="2" fill="#756c58"/><circle cx="137" cy="63" r="15" fill="#202a25"/><circle cx="137" cy="63" r="10" fill="#4f6257"/><circle cx="134" cy="59" r="3" fill="#b5c3a7" stroke="none"/></g></svg>`,
  },
];

const ARCHIVE_ROOM_SVG = `<svg class="archive-scene" viewBox="0 0 1000 465" aria-hidden="true" fill="none" xmlns="http://www.w3.org/2000/svg"><defs>
<radialGradient id="daylight-gradient"><stop id="spill-color" stop-color="#dbb488" stop-opacity=".12"/><stop offset="1" stop-color="#dbb488" stop-opacity="0"/></radialGradient><radialGradient id="ambient"><stop stop-color="#332b20" stop-opacity=".62"/><stop offset="1" stop-color="#030303" stop-opacity="0"/></radialGradient><radialGradient id="light"><stop stop-color="#d0a66c" stop-opacity=".22"/><stop offset="1" stop-color="#d0a66c" stop-opacity="0"/></radialGradient><linearGradient id="wood" x2="0" y2="1"><stop stop-color="#69543d"/><stop offset="1" stop-color="#3c2e23"/></linearGradient><linearGradient id="sky" x2="0" y2="1"><stop id="sky-top" stop-color="#142025"/><stop id="sky-bottom" offset="1" stop-color="#344238"/></linearGradient><linearGradient id="beam" x2="0" y2="1"><stop stop-color="#d9b57f" stop-opacity=".18"/><stop offset="1" stop-color="#d9b57f" stop-opacity="0"/></linearGradient></defs>
<ellipse cx="505" cy="250" rx="490" ry="225" fill="url(#ambient)" opacity=".27"/><ellipse id="archive-lamp-glow" cx="898" cy="300" rx="180" ry="150" fill="url(#light)" opacity=".45"/><ellipse id="daylight-spill" cx="828" cy="266" rx="150" ry="110" fill="url(#daylight-gradient)" opacity="0"/><path d="M33 400H967M27 419H973M17 441H983M150 400l-38 65m230-65-18 65m190-65v65m183-65 20 65m150-65 38 65" stroke="#2c261e" stroke-width="1"/><ellipse cx="653" cy="427" rx="284" ry="24" fill="#2d2a21" stroke="#493e2d"/><ellipse cx="653" cy="427" rx="263" ry="17" stroke="#66543a" opacity=".55"/>
<g stroke="#6b5741" stroke-linejoin="round"><rect x="37" y="119" width="633" height="273" rx="3" fill="#34291e"/><rect x="46" y="129" width="615" height="239" rx="2" fill="#191713"/><rect x="43" y="112" width="624" height="12" rx="2" fill="#4b392b"/><path d="M48 123h613" stroke="#9b815d" opacity=".5"/><path d="M253 130v237m204-237v237" stroke="#4e3d2d" stroke-width="9"/><path d="M48 247h612" stroke="#4e3d2d" stroke-width="10"/><path d="M50 242h608M50 367h608" stroke="#8b7252"/><rect x="45" y="369" width="617" height="22" rx="1" fill="#4b392b"/><path d="M54 391v9m597-9v9" stroke-width="7"/><path d="M63 379h579" opacity=".35"/></g>
<g stroke="#8e7b60" stroke-width="1" stroke-linejoin="round"><rect x="62" y="106" width="105" height="6" rx="1" fill="#6b775f"/><rect x="69" y="99" width="89" height="7" rx="1" fill="#a89574"/><rect x="80" y="93" width="77" height="6" rx="1" fill="#715940"/>
<g transform="translate(220 88)" stroke-linecap="round" stroke-linejoin="round">
 <ellipse cx="17" cy="21" rx="49" ry="3" fill="#211b15" stroke="none"/>
 <g id="sleeping-cat"><path d="M-8 12Q-8-7 14-8Q37-10 42 5Q46 20 27 21L-1 21Z" fill="#ad906d" stroke="#c2a380"/>
 <path d="M22-7q-7 5-5 10m13-7q-7 5-4 10" stroke="#80674e" fill="none" opacity=".75"/>
 <path d="M-30 7l-2-20 13 8 13-9 3 17q5 12-10 17-17 3-21-7z" fill="#c3a27e" stroke="#d2b28d"/>
 <path d="m-29-9 7 6-7 1m17-2 4-5 2 8" stroke="#95775d" fill="none"/>
 <path d="M-29 6q3 4 7 0m8 0q3 4 7 0m-13 6 2 2 2-2" stroke="#554438" fill="none" stroke-width="1.2"/>
 <path d="M37 12q-2 13-18 10h-14" stroke="#c5a682" stroke-width="6" fill="none"/>
 <path d="M-28 18h10m11 1h8" stroke="#8a7055"/>
 </g>
</g>
<g transform="translate(292 69)" stroke="#9d865e"><rect x="-16" y="5" width="32" height="33" rx="12" fill="#aa936a"/><path d="M-9 8q-9 14 0 27m9-28v29m9-28q9 14 0 27" fill="none" stroke="#705b41"/><path d="M-11 40h22" stroke="#544532" stroke-width="4"/><path d="M-6 0h12" stroke="#544532" stroke-width="3"/></g>
<g transform="translate(341 65) rotate(-7 22 24)"><rect width="44" height="45" rx="5" fill="#6b705c"/><rect x="6" y="5" width="32" height="22" rx="2" fill="#202a21"/><path d="M11 16h22" stroke="#9ca987" opacity=".7"/><path d="M13 32v9m-5-4h10" stroke="#b4b69a" stroke-width="3"/><circle cx="32" cy="35" r="3" fill="#9d6e59"/></g>
<rect x="431" y="68" width="18" height="43" rx="2" fill="#57634d"/><rect x="451" y="58" width="22" height="53" rx="2" fill="#9b8b6b"/><rect x="476" y="75" width="15" height="36" rx="2" fill="#6b5843"/><path d="M437 78h7m20-10h-8m23 16h8"/>
<rect x="584" y="85" width="38" height="26" rx="3" fill="#534533"/><path d="M603 85q-30-25-23-42 23 9 23 42m0 0q-3-41 15-48 12 23-15 48m0 0q20-30 32-27-4 21-32 27" fill="#657657" stroke="#82906e"/><path d="M603 85V53" stroke="#9ca387"/></g>
<g stroke="#6b5944" stroke-linejoin="round"><g id="time-window"><rect x="722" y="69" width="218" height="168" rx="3" fill="#32281e"/><rect id="window-sky" x="731" y="78" width="200" height="150" rx="2" fill="url(#sky)"/><g id="window-sun" opacity="0"><circle id="sun-halo" cx="893" cy="111" r="24" fill="#e5bf8c" opacity=".12" stroke="none"/><circle id="sun-disc" cx="893" cy="111" r="14" fill="#e5bf8c" stroke="none"/></g><g id="window-moon"><circle cx="893" cy="111" r="24" fill="#c2c4ab" opacity=".05" stroke="none"/><circle cx="893" cy="111" r="14" fill="#d8d7bd" stroke="none"/></g><g id="window-stars" fill="#c1c3a9" stroke="none"><circle cx="752" cy="99" r="1"/><circle cx="786" cy="111" r="1"/><circle cx="846" cy="93" r="1"/><circle cx="912" cy="148" r=".8"/></g><path id="window-hills-far" d="m731 196 36-44 23 20 36-43 33 38 20-15 52 35v41H731z" fill="#3b493d" stroke="none"/><path id="window-hills-near" d="m731 208 52-23 39 16 34-17 75 23v21H731z" fill="#202e26" stroke="none"/><path d="M831 78v150M731 153h200" stroke="#504b3d" stroke-width="4"/><rect x="715" y="237" width="232" height="7" rx="1" fill="#4b392b"/></g>
<rect x="710" y="314" width="242" height="12" rx="2" fill="#4b392b"/><rect x="720" y="326" width="222" height="58" rx="2" fill="#362b20"/><rect x="730" y="333" width="99" height="42" rx="2" fill="#44372a"/><rect x="833" y="333" width="99" height="42" rx="2" fill="#44372a"/><path d="M765 344h27m76 0h27" stroke="#a18a68" stroke-width="3"/><path d="M724 384v16m214-16v16" stroke-width="5"/><rect x="714" y="295" width="234" height="20" rx="7" fill="#75735e" stroke="#94876c"/><path d="M728 296q-10-29 5-40l44 3q10 16 4 36z" fill="#4a6047" stroke="#7e8d6f"/><path d="m747 260 13 32" stroke="#7b896d" opacity=".6"/><path d="M800 308q7-21 17-14l42 2v44l-46 6z" fill="#5c6750" stroke="#79836a"/><path d="M820 306v34m8-34v32m8-32v30" stroke="#849075" opacity=".5"/>
<g transform="translate(883 281) rotate(-4)"><path d="M-18 0q14-5 23 2 12-6 25-1l-1 13q-13-4-24 2-10-6-24-2z" fill="#bba787" stroke="#79694f"/><path d="M5 2v14m-19-10 13 1m-13 3 13 1m11-5 15-2m-15 6 15-2" stroke="#86765e" stroke-width=".7"/></g>
</g>
<g transform="translate(674 23) rotate(-5 35 45)"><rect x="0" y="0" width="62" height="91" rx="1" fill="#51412f" stroke="#7e684a"/><rect x="4" y="4" width="54" height="83" fill="#b3a07c"/><text x="31" y="18" text-anchor="middle" font-family="Georgia" font-style="italic" font-size="9" fill="#55432e">Weekend.</text><rect x="10" y="26" width="42" height="42" fill="#68786a"/><circle cx="39" cy="37" r="9" fill="#d0b589"/><path d="M10 61 25 40 35 52 43 43 52 54v14H10z" fill="#414e40"/><path d="M17 76h28m-20 5h13" stroke="#74634a" stroke-width=".8"/></g>
<g id="window-lamp" transform="translate(242 145.5) scale(0.72)" stroke="#a48b65"><path d="M950 234v-64l-17-18" stroke-width="2.6"/><path d="M916 147q11-18 23 0l9 23h-41z" fill="#bba079"/><path id="window-lamp-beam" d="m907 170-24 65h80l-15-65z" fill="url(#beam)" stroke="none"/><ellipse id="archive-lamp-bulb" cx="928" cy="170" rx="20" ry="2.3" fill="#e5cda0"/><path d="M940 234h20" stroke-width="4" stroke-linecap="round"/></g></svg>`;

export function archive() {
  if (query.get("view") === "reels") {
    const search = el("form", "inline-form");
    search.setAttribute("role", "search");
    const field = searchField("Find a saved reel", "Find a saved reel…");
    field.className = "archive-search";
    const find = action("Search", null, "btn primary");
    find.type = "submit";
    search.append(field, find);
    const results = el("div");
    const refresh = postPages(results, () => ({ query: field.value.trim() }), () => "all");
    search.addEventListener("submit", (event) => {
      event.preventDefault();
      refresh();
    });
    field.addEventListener("search", () => {
      if (!field.value) refresh();
    });
    setAskContext({
      key: "archive-reels",
      label: "All saved reels",
      scope: "homepage",
      placeholder: "Ask about your saved reels…",
    });
    page.append(heading("", "All saved reels"), archiveTabs("All saved reels"), search, results);
    refresh();
    return;
  }

  document.title = "Archive | ReelMind";
  const shell = el("div", "archive-shell");
  const intro = el("div", "archive-intro");
  intro.append(el("h1", "", "Archive."), el("p", "", "A room for what you keep."));

  const toolbar = el("div", "archive-toolbar");
  const allReels = link("All saved reels", "/archive?view=reels", "btn primary archive-all-reels");
  const browseButton = el("button", "archive-text-btn", "Browse all collections →");
  browseButton.type = "button";
  toolbar.append(allReels, browseButton);
  if (accountKey) toolbar.append(link("Import saved reels", "/account#upload-export", "back"));

  const roomSection = el("section");
  const roomBox = el("div", "archive-room");
  roomBox.innerHTML = ARCHIVE_ROOM_SVG + `<svg aria-hidden="true" class="portrait-cabinet-top" viewBox="0 0 320 60"><g stroke="#8f795a" stroke-linejoin="round"><path d="M11 53H309" stroke="#655039" stroke-width="5"/><rect fill="#887657" height="9" rx="2" width="73" x="22" y="42"/><rect fill="#61725a" height="8" rx="2" width="61" x="29" y="33"/><rect fill="#9e8767" height="8" rx="2" width="55" x="38" y="25"/><g transform="translate(131 40)"><ellipse cx="8" cy="0" fill="#a59173" rx="27" ry="14"/><circle cx="-15" cy="2" fill="#b5a080" r="10"/><path d="m-22-4-2-11 10 7 7-8v13" fill="#b5a080"/><path d="M-19 3q3 3 6 0m27 2q14 5 14-4" fill="none" stroke="#66503e" stroke-width="2"/></g><rect fill="#65715a" height="37" rx="4" width="30" x="180" y="15"/><rect fill="#26342b" height="13" rx="2" width="20" x="185" y="20"/><path d="M188 42h8m-4-4v8" stroke="#bbb394"/><circle cx="203" cy="43" fill="#ad8965" r="2"/><path d="M276 36q-21-13-17-27 17 5 17 27m0 0q-1-30 11-34 7 17-11 34m0 0q18-24 30-15-9 15-30 15" fill="#788b66"/><path d="M264 36h25l-4 17h-17Z" fill="#7b674c"/></g></svg>`;

  const shelfButtons = SHELF_SLOTS.map((slot) => {
    const button = el("button", "shelf-item");
    button.type = "button";
    button.style.setProperty("--x", slot.x);
    button.style.setProperty("--y", slot.y);
    button.style.setProperty("--w", slot.w);
    button.style.setProperty("--h", slot.h);
    button.innerHTML = slot.art;
    const label = el("span", "shelf-label");
    const nameEl = el("span", "", "—");
    const countEl = el("small", "", "0");
    label.append(nameEl, countEl);
    button.append(label);
    roomBox.append(button);
    return { button, nameEl, countEl };
  });

  const mobileWindow = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  mobileWindow.setAttribute("class", "mobile-window");
  mobileWindow.setAttribute("viewBox", "710 62 255 185");
  mobileWindow.setAttribute("aria-hidden", "true");
  mobileWindow.innerHTML = '<use href="#time-window"/>';

  const compact = el("div", "archive-compact", "Your archive · collections");
  const roomMessage = status("Loading collections…");
  roomBox.hidden = true;
  mobileWindow.hidden = true;
  compact.hidden = true;
  roomSection.append(roomMessage, roomBox, mobileWindow, compact);

  const listSection = el("section", "archive-list-panel");
  listSection.hidden = true;
  const listTop = el("div", "archive-list-top");
  const listHeading = el("h2", "", "Collections.");
  const listControls = el("div", "archive-list-controls");
  const searchInput = el("input", "archive-search");
  searchInput.type = "search";
  searchInput.placeholder = "Find a collection…";
  searchInput.setAttribute("aria-label", "Find a collection");
  const refreshBtn = action("Refresh exports", async () => {
    refreshBtn.disabled = true;
    listMessage.textContent = "Refreshing exports…";
    try {
      const result = await api("/api/import", {});
      allCollections = await collectionMetadata("all");
      bindShelf();
      renderList();
      listMessage.textContent = `Exports refreshed (${number(result.new_posts || 0)} new).`;
    } catch (error) {
      listMessage.textContent = error.message;
    } finally {
      refreshBtn.disabled = false;
    }
  }, "quiet");
  listControls.append(searchInput, link("Manage collections", "/archive/collections", "back"),
                      accountKey ? link("Import saved reels", "/account#upload-export", "back") : refreshBtn);
  listTop.append(listHeading, listControls);

  const listMessage = status();
  const rowsTarget = el("div");
  listSection.append(listTop, listMessage, rowsTarget);

  const detailSection = el("section");
  detailSection.hidden = true;
  const detailHead = el("div", "archive-detail-head");
  const detailTitle = el("h2");
  const detailMeta = el("p", "archive-detail-meta");
  detailHead.append(detailTitle, detailMeta);
  let detailMode = "all";
  let reloadDetail = () => {};
  const detailFilters = filterBar([["all", "All"], ["observed", "Observed"], ["unobserved", "Unobserved"], ["retrieved", "Retrieved"]], (nextMode) => {
    detailMode = nextMode;
    reloadDetail();
  });
  const reelsTarget = el("div");
  reelsTarget.setAttribute("aria-live", "polite");
  detailSection.append(detailHead, detailFilters, reelsTarget);

  shell.append(intro, toolbar, roomSection, listSection, detailSection);
  page.append(shell);
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    shell.animate(
      [
        { opacity: 0, transform: "translateX(-28px)" },
        { opacity: 1, transform: "none" },
      ],
      { duration: 340, easing: "cubic-bezier(.22,.75,.22,1)", fill: "both" },
    );
  }

  let mode = "room";
  const navStack = ["room"];
  let activeCollection = null;
  let allCollections = [];

  setBackHandler(() => {
    if (navStack.length > 1) {
      navStack.pop();
      const prev = navStack[navStack.length - 1];
      showMode(prev);
      if (prev === "list") renderList();
      return true;
    }
    return false;
  });

  function syncAsk() {
    if (mode === "detail" && activeCollection) {
      setAskContext({
        key: `collection:${activeCollection.collection_id}`,
        label: activeCollection.name,
        scope: "archive",
        collectionId: activeCollection.collection_id,
        placeholder: `Ask about ${activeCollection.name}…`,
        suggestion: `What are the main ideas in ${activeCollection.name}?`,
      });
    } else {
      setAskContext({
        key: "archive",
        label: "Saved archive",
        scope: "archive",
        placeholder: "Ask about your saved collections…",
        suggestion: "Which collection has the most reels?",
      });
    }
  }

  function showMode(nextMode) {
    mode = nextMode;
    roomSection.hidden = nextMode !== "room";
    listSection.hidden = nextMode !== "list";
    detailSection.hidden = nextMode !== "detail";
    toolbar.hidden = nextMode !== "room";
    if (nextMode !== "detail") activeCollection = null;
    syncAsk();
  }

  function pushMode(nextMode) {
    if (navStack[navStack.length - 1] !== nextMode) navStack.push(nextMode);
    showMode(nextMode);
  }

  function openCollection(col) {
    if (!col) return;
    activeCollection = col;
    detailMode = "all";
    detailFilters.querySelectorAll(".tab").forEach((btn, idx) => btn.setAttribute("aria-pressed", String(idx === 0)));
    pushMode("detail");
    const cleanName = (col.name || "").trim();
    detailTitle.textContent = `${cleanName}.`;
    detailMeta.textContent = `${number(col.reel_count)} saved reels · ${col.origin}`;
    reloadDetail = postPages(reelsTarget, () => ({ collection_id: col.collection_id }), () => detailMode, col.collection_id);
    reloadDetail();
  }

  function renderList() {
    const term = searchInput.value.trim().toLocaleLowerCase();
    const visible = allCollections.filter((col) => (col.name || "").toLocaleLowerCase().includes(term));
    rowsTarget.replaceChildren();
    for (const col of visible) {
      const cleanName = (col.name || "").trim();
      const btn = el("button", "archive-row");
      btn.type = "button";
      const mini = el("span", "archive-mini", "▱");
      const info = el("span", "info");
      info.append(el("strong", "", cleanName), el("small", "", `${number(col.reel_count)} reels · ${col.origin}`));
      btn.append(mini, info);
      btn.addEventListener("click", () => openCollection(col));
      rowsTarget.append(btn);
    }
    if (!visible.length) {
      rowsTarget.append(status(allCollections.length ? "No matching collections." : "No collections saved yet."));
    }
  }

  function bindShelf() {
    const empty = !allCollections.length;
    roomBox.hidden = mobileWindow.hidden = compact.hidden = empty;
    roomMessage.textContent = empty ? "No collections yet. You can still browse all saved reels." : "";
    const sorted = [...allCollections]
      .filter((col) => (col.name || "").trim().length > 1)
      .sort((a, b) => (b.reel_count || 0) - (a.reel_count || 0));
    const pool = sorted.length >= SHELF_SLOTS.length
      ? sorted
      : [...allCollections].sort((a, b) => (b.reel_count || 0) - (a.reel_count || 0));
    const assigned = new Array(SHELF_SLOTS.length).fill(null);
    const used = new Set();
    SHELF_SLOTS.forEach((slot, index) => {
      const match = pool.find((col) => !used.has(col.collection_id) && slot.match.test(col.name || ""));
      if (match) {
        assigned[index] = match;
        used.add(match.collection_id);
      }
    });
    SHELF_SLOTS.forEach((_, index) => {
      if (!assigned[index]) {
        const next = pool.find((col) => !used.has(col.collection_id));
        if (next) {
          assigned[index] = next;
          used.add(next.collection_id);
        }
      }
    });
    shelfButtons.forEach((slot, index) => {
      const col = assigned[index];
      if (col) {
        const cleanName = (col.name || "").trim();
        slot.nameEl.textContent = cleanName;
        slot.countEl.textContent = number(col.reel_count);
        slot.button.disabled = false;
        slot.button.setAttribute("aria-label", `Open ${cleanName}, ${number(col.reel_count)} reels`);
        slot.button.onclick = () => openCollection(col);
      } else {
        slot.nameEl.textContent = "Empty";
        slot.countEl.textContent = "0";
        slot.button.disabled = true;
        slot.button.setAttribute("aria-label", "Empty shelf compartment");
        slot.button.onclick = null;
      }
    });
  }

  async function loadCollections() {
    try {
      allCollections = await collectionMetadata("all");
      bindShelf();
      if (mode === "list") renderList();
    } catch (error) {
      roomMessage.textContent = error.message;
      listMessage.textContent = error.message;
    }
  }

  browseButton.addEventListener("click", () => {
    pushMode("list");
    renderList();
  });
  searchInput.addEventListener("input", renderList);

  mountLivingWindow({
    lampGlowId: "archive-lamp-glow",
    lampGlowScale: 0.45,
    lampBeamId: "window-lamp-beam",
    lampBeamScale: 1,
    lampBulbId: "archive-lamp-bulb",
    lampBulbLit: "#e5cda0",
  });
  showMode("room");
  loadCollections();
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
  setAskContext({
    key: "collections",
    label: "Collections",
    scope: "homepage",
    placeholder: "Ask about your collections…",
    suggestion: "Which collections have the most posts?",
  });
  page.append(title, archiveTabs("Collections"), create, message, filters, list);
  load();
}

export async function collection() {
  const id = query.get("id");
  const message = status("Loading collection…");
  const results = el("div");
  let searchFilters = { collection_id: id };
  const refresh = postPages(results, () => searchFilters, () => "all", id);
  setAskContext({
    key: `collection-${id}`,
    label: "Active collection",
    scope: "archive",
    collectionId: Number(id),
    placeholder: "Ask about reels in this collection…",
    suggestion: "What topics appear in this collection?",
  });
  page.append(message);
  try {
    const match = (await collectionMetadata("all")).find((item) => String(item.collection_id) === id);
    if (!match) throw new Error("This collection could not be found.");
    setAskContext({
      key: `collection-${id}`,
      label: match.name || "Unnamed collection",
      scope: "archive",
      collectionId: Number(id),
      placeholder: `Ask about “${match.name || "this collection"}”…`,
      suggestion: "What topics appear in this collection?",
    });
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
  page.append(message);
  try {
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(id)) throw new Error("Choose a saved post from Archive.");
    const result = await api("/api/posts?" + new URLSearchParams({ query: `https://www.instagram.com/reel/${id}/` }));
    const reel = result.items[0];
    if (!reel) throw new Error("This post could not be found in Archive.");
    message.remove();
    setAskContext({
      key: `reel-${reel.reel_id}`,
      label: reel.caption ? reel.caption.slice(0, 48) : reel.reel_id,
      scope: "observatory",
      reelIds: [reel.reel_id],
      items: [reel],
      placeholder: "Ask about this reel…",
      suggestion: "What are the key takeaways from this reel?",
    });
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
    page.append(el("h2", "section-title", "Personal collections"), note);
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

import { $, action, api, el, filterBar, heading, original, page, readSession, row, stamp, status } from "./study-common.js";
import { mountPrompt, scopedPrompt } from "./study-prompt.js";

export function keepDiscovery(title, body, sources, output) {
  const keep = action("Keep in Ideas", async () => {
    keep.disabled = true;
    try {
      await api("/api/ideas", {
        title: title.slice(0, 160), body: body.slice(0, 2000), sources: [...new Set(sources)].slice(0, 6),
      });
      output.textContent = "Saved to Ideas.";
    } catch (error) { output.textContent = error.message; keep.disabled = false; }
  });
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
  const resultSection = el("section", "study-prompt-output");
  resultSection.hidden = true;
  resultSection.setAttribute("aria-live", "polite");
  const journal = el("section");
  journal.setAttribute("aria-label", "Journal entries");
  journal.setAttribute("aria-live", "polite");
  let filter = "all";
  let saved = [];
  let matching = null;
  const inquiries = readSession("reelmind.inquiries", []).map((item) => ({
    title: item.prompt, body: item.summary, created_at: item.created_at, inquiry: true, sources: [],
  }));
  function render() {
    const typed = (matching || [...saved, ...inquiries].sort((a, b) => b.created_at - a.created_at))
      .filter((item) => filter === "all" || (item.inquiry ? "inquiry" : item.title ? "discovery" : "remark") === filter);
    journal.replaceChildren(...typed.map((item) => {
      const card = el("article", "journal");
      if (item.id) card.id = "idea-" + item.id;
      const date = new Date(item.created_at * 1000);
      const stamp = el("time", "", new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date));
      stamp.dateTime = date.toISOString();
      const category = item.inquiry ? "Inquiry in this tab" : item.title ? "Saved discovery" : "Personal remark";
      card.append(el("div", "eyebrow", category), stamp);
      if (item.title) card.append(el("h3", "", item.title));
      card.append(el("p", "", item.body));
      for (const href of item.sources) { const source = original(href); if (source) card.append(source); }
      return card;
    }));
    if (!typed.length) journal.append(status("No entries in this view yet."));
  }
  const filters = filterBar([["all", "All"], ["inquiry", "Inquiries"], ["remark", "Remarks"], ["discovery", "Saved discoveries"]],
    (value) => { filter = value; render(); });
  function showAll() {
    filter = "all";
    for (const button of filters.children) button.setAttribute("aria-pressed", String(button === filters.firstElementChild));
  }
  mountPrompt({ label: "My ideas", placeholder: "Ask about your notes…", submit: async (prompt) => {
    const result = await scopedPrompt("ideas", prompt);
    showAll();
    resultSection.replaceChildren(el("h2", "section-title", result.title), el("p", "desc", result.summary));
    if (result.saved) {
      saved = [result.saved, ...saved.filter((item) => item.id !== result.saved.id)];
      matching = null;
    } else {
      matching = result.items;
      if (result.highlights.length) {
        const highlights = el("ul", "excerpt");
        for (const item of result.highlights) {
          const point = el("li");
          point.append(originalNote(item));
          highlights.append(point);
        }
        resultSection.append(highlights);
      }
      let offset = result.next_offset;
      const moreNotes = action("Load more matching notes", async () => {
        moreNotes.disabled = true;
        try {
          const next = await scopedPrompt("ideas", prompt, { offset });
          if (!matching || !moreNotes.isConnected) return;
          const unique = new Map([...matching, ...next.items].map((item) => [item.id, item]));
          matching = [...unique.values()];
          offset = next.next_offset;
          moreNotes.hidden = offset === null;
          render();
        } catch (error) { message.textContent = error.message; }
        finally { moreNotes.disabled = false; }
      });
      moreNotes.hidden = offset === null;
      resultSection.append(moreNotes);
      resultSection.append(action("Show all entries", () => {
        matching = null;
        resultSection.hidden = true;
        showAll();
        render();
      }));
    }
    resultSection.hidden = false;
    render();
  } });
  page.append(heading("", "Ideas.", "Your thoughts, questions and discoveries."), form, message, resultSection, filters, journal);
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
      matching = null;
      resultSection.hidden = true;
      field.value = "";
      message.textContent = "Remark saved.";
      field.focus();
      render();
    } catch (error) { message.textContent = error.message; }
    finally { save.disabled = false; }
  });
}

function originalNote(item) {
  const link = el("a", "result-source", item.text);
  link.href = "#idea-" + item.id;
  return link;
}

export function observatory() {
  $("study").classList.add("observatory-shell");
  $("study-page").classList.add("observatory-page");
  const details = el("div", "inspect observatory-inspect");
  details.innerHTML = `
    <section aria-label="Evidence frame">
      <div class="observatory-stage">
        <figure id="evidence-frame" hidden><img alt="Analysis evidence frame"><figcaption></figcaption></figure>
        <div class="observatory-placeholder"><p id="evidence-hint">Choose a retrieved reel to view its evidence.</p></div>
      </div>
      <div id="evidence-timeline" class="frames" aria-label="Transcript timestamps"></div>
    </section>
    <section class="observation" aria-label="Analysis">
      <p class="eyebrow">Observation</p>
      <h2 id="analysis-title">Choose a reel.</h2>
      <p id="analysis-status" class="desc" role="status">Evidence appears when analysis is available.</p>
      <blockquote id="evidence-quote" aria-live="polite" hidden></blockquote>
      <div id="evidence-actions"></div>
      <details class="observation-details" hidden>
        <summary>Transcript and on-screen text</summary>
        <h3>On-screen text</h3><p id="evidence-ocr" class="excerpt"></p>
        <h3>Speech transcript</h3><ol id="evidence-speech" class="transcript"></ol>
      </details>
    </section>`;
  const recent = el("div");
  const output = el("section", "study-prompt-output");
  output.hidden = true;
  output.setAttribute("aria-live", "polite");
  const context = el("p", "eyebrow evidence-context", "Evidence");
  const retrievedSection = el("section", "observatory-retrieved");
  retrievedSection.append(el("h2", "", "Retrieved reels."), el("p", "desc", "Revisit the sources you have explored."), recent);
  page.append(heading("02 / Understand", "Observatory.", "Look beyond the moving pictures."), context, details, output, retrievedSection);
  const retrieved = readSession("reelmind.retrieved", []);
  const frame = $("evidence-frame");
  const image = frame.querySelector("img");
  const timeline = $("evidence-timeline");
  const quote = $("evidence-quote");
  const actions = $("evidence-actions");
  const more = details.querySelector(".observation-details");
  let selected;
  let version = 0;

  const composer = mountPrompt({ label: "Retrieved reels", placeholder: "Ask about your retrieved reels…", submit: async (prompt) => {
    const group = !selected || /\b(?:these|those|all|retrieved|compare|across)\b/i.test(prompt);
    const ids = group ? retrieved.map((reel) => reel.reel_id) : [selected.reel_id];
    composer.setScope(group ? "Retrieved reels" : "Selected reel");
    const result = await scopedPrompt("observatory", prompt, { reel_ids: ids });
    output.replaceChildren(el("h2", "section-title", result.title), el("p", "desc", result.summary));
    for (const item of result.items) {
      const citation = el("article", "journal");
      const title = [item.kind, item.at_s === null ? "" : stamp(item.at_s)].filter(Boolean).join(" · ");
      const link = original(item.url);
      const reel = retrieved.find((candidate) => candidate.reel_id === item.reel_id);
      if (link) {
        link.textContent = reel?.caption?.slice(0, 110) || "Open supporting reel ↗";
        link.title = "Open supporting reel in Instagram";
      }
      citation.append(el("div", "eyebrow", title), el("p", "excerpt", item.text));
      if (link) citation.append(link);
      output.append(citation);
    }
    output.hidden = false;
    output.scrollIntoView({ block: "nearest" });
  } });

  function renderEvidence(report, reel, button) {
    const segments = report.segments || [];
    const hasVisualEvidence = Boolean(report.frame);
    const hasTextEvidence = Boolean(report.ocr || segments.length);
    const note = $("analysis-status");
    const missing = report.state === "unavailable" ? "Evidence is currently unavailable." :
      report.state === "partial" ? "Only part of the analysis is available." :
        report.state === "ready" ? "Analysis is ready." : "Analysis is needed for this reel.";
    note.textContent = missing;
    $("evidence-hint").textContent = hasTextEvidence ? "No frame is available for this reel." : missing;
    context.textContent = report.state === "ready" ? "Evidence · Analyzed reel" : "Evidence · " + missing.replace(/\.$/, "");
    button.querySelector(".state").textContent = report.state === "ready" ? "Observed" :
      report.state === "partial" ? "Partial evidence" : report.state === "unavailable" ? "Unavailable" : "Analysis needed";
    if (hasVisualEvidence) {
      image.src = report.frame.url;
      frame.querySelector("figcaption").textContent = report.frame.at_s === null ? "Evidence frame" :
        "Evidence frame · " + stamp(report.frame.at_s);
      frame.hidden = false;
    }
    const excerpts = segments.slice(0, 4);
    timeline.replaceChildren(...excerpts.map((segment, index) => {
      const item = action(stamp(segment.start_s), () => {
        quote.textContent = segment.text;
        for (const peer of timeline.children) peer.setAttribute("aria-pressed", String(peer === item));
      }, "action filter");
      item.setAttribute("aria-label", "Transcript at " + stamp(segment.start_s));
      item.setAttribute("aria-pressed", String(index === 0));
      return item;
    }));
    quote.hidden = !excerpts.length;
    quote.textContent = excerpts[0]?.text || "";
    $("evidence-ocr").textContent = report.ocr || "No on-screen text is available.";
    $("evidence-speech").replaceChildren(...segments.map((segment) => {
      const item = el("li");
      item.append(el("time", "", stamp(segment.start_s) + " to " + stamp(segment.end_s)), el("span", "", segment.text));
      return item;
    }));
    more.hidden = !hasTextEvidence;
    const external = original(reel.url);
    if (hasTextEvidence) {
      const text = excerpts.map((s) => stamp(s.start_s) + " " + s.text).concat(report.ocr || []).join("\n");
      const feedback = status();
      actions.append(keepDiscovery(reel.caption || "Reel observation", text, external ? [reel.url] : [], feedback), feedback);
    }
    if (external) actions.append(external);
  }

  async function select(reel, button) {
    const current = ++version;
    selected = reel;
    composer.setScope("Selected reel");
    for (const sibling of recent.querySelectorAll("button")) {
      sibling.setAttribute("aria-pressed", String(sibling === button));
    }
    $("analysis-title").textContent = reel.caption || "Selected reel.";
    $("analysis-status").textContent = "Checking for evidence…";
    $("evidence-hint").textContent = "Checking for evidence…";
    context.textContent = "Evidence · Checking";
    frame.hidden = true;
    image.removeAttribute("src");
    quote.hidden = true;
    more.hidden = true;
    more.open = false;
    timeline.replaceChildren();
    actions.replaceChildren();
    try {
      const report = await api("/api/evidence?" + new URLSearchParams({ reel_id: reel.reel_id }));
      if (current === version) renderEvidence(report, reel, button);
    } catch (error) {
      if (current === version) {
        $("analysis-status").textContent = error.message;
        $("evidence-hint").textContent = "Evidence is currently unavailable.";
        context.textContent = "Evidence · Unavailable";
      }
    }
  }
  image.addEventListener("error", () => {
    frame.hidden = true;
    $("evidence-hint").textContent = "The evidence frame is unavailable.";
  });
  for (const reel of retrieved) {
    const button = row({ title: reel.caption || "Instagram post", detail: reel.collections?.join(" · ") || reel.reel_id,
      indicator: "Retrieved", onSelect: () => select(reel, button) });
    button.setAttribute("aria-pressed", "false");
    recent.append(button);
  }
  if (retrieved.length === 1) select(retrieved[0], recent.firstElementChild);
  if (!retrieved.length) recent.append(status("Search your archive to bring relevant reels into Observatory."));
}

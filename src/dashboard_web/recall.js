import { action, api, el, stamp } from "./study-common.js";

export function mountRecall(panel, { demo = false, onSuggestion }) {
  const notice = el("p", "notice");
  notice.setAttribute("role", "status");
  const results = el("section");
  results.setAttribute("aria-label", "Retrieved evidence");
  const related = el("aside");
  panel.append(notice, results, related);
  panel.hidden = true;
  let current = 0;

  function excerpt(source) {
    const quote = el("blockquote");
    const time = source.at_s == null ? "" : " · " + stamp(source.at_s);
    quote.append(el("small", "", source.kind + time), document.createTextNode(source.text));
    return quote;
  }

  function practice(source) {
    const card = el("details");
    const words = source.text.match(/[\p{L}]{5,}/gu) || [];
    const word = words.sort((a, b) => b.length - a.length)[0];
    if (!word) return card;
    card.append(el("summary", "", "Test yourself"));
    card.append(el("p", "", source.text.replace(word, "_____")));
    card.ontoggle = () => {
      for (const quote of card.parentElement?.querySelectorAll("blockquote") || []) quote.hidden = card.open;
    };
    const reveal = action("Reveal word", () => reveal.replaceWith(el("strong", "", word)));
    card.append(reveal);
    return card;
  }

  function resultCard(item, session) {
    const card = el("article");
    card.append(el("h2", "", item.caption || "Saved post"));
    if (item.evidence.length) {
      const speech = item.evidence.find(source => source.kind === "Speech");
      if (!speech && item.preview?.kind === "Speech") {
        card.append(el("small", "", "Spoken context"), excerpt(item.preview));
      }
      for (const source of item.evidence) {
        if (source.text !== item.caption) card.append(excerpt(source));
      }
      card.append(practice(speech || item.preview || item.evidence[0]));
    } else {
      card.append(el("p", "", "No directly matching excerpt."));
      if (item.preview) {
        const preview = el("details");
        preview.append(el("summary", "", "View related material"), excerpt(item.preview));
        card.append(preview);
      }
    }
    const controls = el("div", "bar");
    const notice = el("small");
    const votes = demo ? [[1, "Found it"]] : [[1, "That's the one"], [-1, "Wrong match"], [0, "Forget rating"]];
    for (const [vote, label] of votes) {
      const button = action(label, async () => {
        for (const control of controls.children) control.disabled = true;
        try {
          if (!demo) await api("/api/feedback", { query: session.query, reel_id: item.reel_id, vote });
          if (session.id !== current) return;
          for (const control of controls.children) {
            control.setAttribute("aria-pressed", String(vote !== 0 && control === button));
          }
          notice.textContent = demo ? "Found it!" : vote ? "Thanks for the feedback." : "Rating cleared.";
        } catch (err) {
          notice.textContent = err.message;
        } finally {
          for (const control of controls.children) control.disabled = false;
        }
      });
      button.setAttribute("aria-pressed", String(vote !== 0 && item.vote === vote));
      controls.append(button);
    }
    card.append(controls, notice);
    return card;
  }

  function suggestion(label, query = label) {
    return action(label, () => {
      onSuggestion(query);
    });
  }

  function connections(page, query) {
    for (const [topic, links] of Object.entries(page.related)) {
      if (!Object.keys(links).length) continue;
      if (!related.children.length) related.append(el("h2", "", "Concepts saved together"));
      const row = el("div", "bar");
      row.append(el("span", "", topic + " →"));
      for (const [name, count] of Object.entries(links)) row.append(suggestion(name + " (" + count + ")", name));
      related.append(row);
    }
    if (!demo && page.items.some(item => item.needs_analysis && item.vote >= 0)) {
      const button = action("Download and analyze up to 2 matching posts", async () => {
        button.disabled = true;
        try {
          const { jobs } = await api("/api/enrich", { query });
          button.replaceWith(el("p", "", jobs.length + " selected. Check progress in Observatory and search again."));
        } catch (err) {
          button.disabled = false;
          button.textContent = err.message;
        }
      });
      related.append(button);
    }
  }

  return async function search(query) {
    panel.hidden = false;
    const session = { query, id: ++current };
    notice.textContent = "Searching saved passages…";
    results.replaceChildren();
    related.replaceChildren();
    try {
      const page = await api("/api/recall", { query });
      if (session.id !== current) return;
      notice.textContent = page.items.length ? "" : "No matching reels found.";
      for (const item of page.items) results.append(resultCard(item, session));
      connections(page, query);
    } catch (err) {
      if (session.id === current) notice.textContent = err.message;
    }
  };
}

const demoForm = document.querySelector("#recall-demo-form");
if (demoForm) {
  const field = demoForm.querySelector("input");
  const search = mountRecall(document.querySelector("#recall-results"), {
    demo: true,
    onSuggestion(query) {
      field.value = query;
      demoForm.requestSubmit();
    },
  });
  demoForm.addEventListener("submit", event => {
    event.preventDefault();
    const query = field.value.trim();
    if (query) search(query);
  });
  const suggestions = document.querySelector("#suggestions");
  for (const query of ["Tortoise and hare", "Paas wali cab", "Avoid hitting the database repeatedly", "Quantum entanglement"]) {
    suggestions.append(action(query, () => {
      field.value = query;
      demoForm.requestSubmit();
    }));
  }
  field.value = "Tortoise and hare";
  demoForm.requestSubmit();
}

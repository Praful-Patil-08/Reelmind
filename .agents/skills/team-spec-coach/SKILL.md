---
name: team-spec-coach
description: >-
  Use whenever the user asks to build, redesign, modify, or fix a feature, UI,
  or workflow in everyday language. Translates the user's request into precise
  software engineering and product-design wording they can use with a team,
  before or alongside executing the task.
---

# Team Spec Coach

The user wants to learn how to describe product ideas, UI changes, and bugs
using accurate, professional engineering and design terminology suitable for a
production team (tickets, PRs, standups, and design reviews).

## Procedure

Whenever the user asks to build, redesign, change, or fix something:

1. **Always present the "How to say this on a team" translation FIRST** (as
   the opening section before describing or starting the implementation):
   - **Team / Ticket phrasing:** Rewrite the user's request in 1–3 crisp,
     specific sentences naming the **component**, **user trigger**, **expected
     state/behavior**, **data source or API**, and **edge cases / acceptance
     criteria**.
   - **Key vocabulary (2–4 terms max):** Map the user's everyday phrasing to
     the exact engineering or product-design term, with a one-line explanation
     of what it means in practice.
2. **Then proceed directly to building / implementing the idea:**
   - Describe the professional wording first, then execute the code changes
     cleanly (only pause for confirmation if the user explicitly asked for a
     plan first or there is genuine ambiguity).
3. **Keep it grounded and brief:**
   - Only include terms that directly apply to the user's current request.
   - Never lecture or pad with generic definitions.

## Example Mapping Style

- *"I just see 12 reels, I want dots to go to the next page and a load bar"* →
  - **Team phrasing:** *"Add offset-based pagination (12 items per page) to the
    Observatory gallery, with a top loading bar during page fetches and dot
    indicators + Prev/Next controls below the grid."*
  - **Key terms:**
    - **Offset pagination** — loading large result sets in fixed-size slices
      (`limit` + `offset`) instead of a single hardcoded batch.
    - **Loading state / progress indicator** — visual feedback (like a top
      progress bar) while an async API request is in flight.
    - **Fallback placeholder** — intentional UI shown when media (like a
      video frame) does not exist yet.

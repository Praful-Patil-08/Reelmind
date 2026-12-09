"""Sequence caption-backed learning material from a saved search."""

import re


REQUEST = re.compile(
    r"\b(?:road\s*map|learning (?:plan|path)|study plan|where should i start|what should i (?:watch|learn) first|what order should i (?:watch|learn))\b",
    re.I,
)
SUBJECT = re.compile(r"\b(?:road\s*map|learning (?:plan|path)|study plan)\s+"
                     r"(?:to (?:learn|study)|for(?: learning)?|on)\s+(.+)", re.I)
SEARCH_REQUEST = re.compile(r"^(?:find|show|search for|list)(?: me)? (?:saved )?(?:reels|posts)\b", re.I)
STAGES = (
    (
        "Understand the basics",
        "Start here. Write down what the concept does, when you would use it, and one example.",
        r"what (?:is|are)|fundamentals?|basics?|getting started|intr(?:o|oduction)|beginners?|explained|overview",
    ),
    (
        "Build one small example",
        "Follow a walkthrough and recreate the smallest working example yourself.",
        r"build(?:ing)?|built|implement(?:ation|ing)?|step[- ]by[- ]step|hands[- ]on|walkthrough|tutorial|demo",
    ),
    (
        "Add a workflow or integration",
        "Pick one technique from a source and add it to your example. Keep the original version so you can compare.",
        r"tool[- ]calling|function[- ]calling|workflows?|automations?|integration|orchestration|mcp|rag|langgraph|n8n",
    ),
    (
        "Test and refine it",
        "Try one normal case and one failure case. Use the source to decide what to check or improve.",
        r"evaluat(?:e|ion|ing)|evals|test(?:ing|s)?|debug(?:ging)?|guardrails?|error handling|monitoring|production|deploy(?:ment|ing)?",
    ),
)


def is_roadmap_request(prompt):
    return REQUEST.search(prompt) is not None and not SEARCH_REQUEST.match(prompt)


def roadmap_topic(prompt):
    match = SUBJECT.search(prompt)
    if match is None:
        return None
    topic = re.split(r"\s+(?:based on|using|from)\s+(?:the|these|those|my)\b", match[1], maxsplit=1, flags=re.I)[0]
    return topic.strip(" .?!\"“”") or None


def learning_steps(posts, excerpt):
    steps = []
    used = set()
    for title, practice, cues in STAGES:
        pattern = re.compile(r"\b(?:" + cues + r")\b", re.I)
        ranked = []
        for post in posts:
            caption = post["caption"] or ""
            if not caption or post["url"] in used:
                continue
            matches = {match[0].casefold(): match[0] for match in pattern.finditer(caption)}
            if matches:
                ranked.append((len(matches), next(iter(matches.values())), post))
        if not ranked:
            continue
        _, cue, post = max(ranked, key=lambda result: result[0])
        used.add(post["url"])
        steps.append({"title": title, "practice": practice,
                      "source": {"url": post["url"], "cue": cue, "excerpt": excerpt(post["caption"], cue)}})
    return steps

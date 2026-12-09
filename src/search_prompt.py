"""Turn a dashboard question into safe search terms and a learning intent."""

import re


# Request framing. Keep topical nouns such as video, editing, code, and finance.
FILLER = frozenset("""
a about all am an and any are as at be been best browse by can could did do does everything explain find for from get give good
had has have help how i in is it just let like list looking me my of on or our please related recommend recommendations
reel reels post posts saved search see should show some something suggest summarise summarize tell than that the
there these thing things this those to using want was we were what where which who will with would you your
""".split())
WORDS = re.compile(r"[^\W_]+", re.UNICODE)
LEARNING_REQUEST = re.compile(r"\b(?:learn|teach(?: me)?|(?<!case )study|beginner(?:'s)? guide|getting started)\b", re.I)
ALIASES = {
    "ai": ("ai", "artificial intelligence"),
    "agent": ("agent", "agents", "agentic"),
    "agents": ("agent", "agents", "agentic"),
    "agentic": ("agent", "agents", "agentic"),
}


def interpret(query):
    learning = bool(LEARNING_REQUEST.search(query))
    if learning:
        query = LEARNING_REQUEST.sub(" ", query)
    words = WORDS.findall(query)
    terms = {}
    for word in words:
        key = word.casefold()
        if key not in FILLER:
            terms.setdefault(key, word)
    # A short single term can be a topic even when it resembles a connective.
    if not terms and len(words) == 1:
        terms[words[0].casefold()] = words[0]
    return list(terms.values())[:8], learning


def alternatives(word):
    key = word.casefold()
    if key in ALIASES:
        return ALIASES[key]
    if len(key) >= 4 and re.fullmatch(r"[a-z]+", key):
        if key.endswith("ies") and len(key) > 4:
            return key, key[:-3] + "y"
        if key.endswith(("ches", "shes", "xes", "sses")):
            return key, key[:-2]
        if key.endswith("s") and not key.endswith(("ss", "us", "is")):
            return key, key[:-1]
        if key.endswith(("ch", "sh", "x", "ss")):
            return key, key + "es"
        return key, key + "s"
    return (key,)


def query_expression(groups, separator):
    # Terms come from WORDS or fixed aliases. Quoting keeps punctuation out of FTS syntax.
    return separator.join("(" + " OR ".join(f'"{term}"' for term in group) + ")" for group in groups)


def matches_text(groups, text):
    normalized = " " + " ".join(WORDS.findall(text.casefold())) + " "
    return any(f" {term} " in normalized for group in groups for term in group)

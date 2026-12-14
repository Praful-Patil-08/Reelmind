"""Small synthetic regression benchmark. Single designated target per query."""

from math import ceil, log2
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from src.catalog import local_catalog
from src.recall import feedback, search
from src.sample_library import seed

CASES = [
    ("Floyd cycle detection", "Floyd"),
    ("linked list", "Floyd"),
    ("tortoise and hare", "Floyd"),
    ("two people running at different speeds", "Floyd"),
    ("tez aur dheere wala pointer", "Floyd"),
    ("binary search", "Bisect"),
    ("guess the number", "Bisect"),
    ("sorted array aadha", "Bisect"),
    ("remember previous calculations", "Memo"),
    ("avoid hitting database repeatedly", "Cache"),
    ("nearby drivers", "Geo"),
    ("paas wali cab", "Geo"),
    ("hallucinations", "Ground"),
    ("similar meaning", "Vectors"),
    ("cosine similarity", "Vectors"),
    ("tool calling loop", "Tools"),
    ("tool discovery", "Protocol"),
    ("moving window", "Window"),
    ("too many requests", "Bucket"),
    ("asynchronous tasks", "Jobs"),
    ("sabse chota rasta", "Graph"),
    ("foreign key", "Data"),
    ("runner chasing another around a ring", "Floyd"),
    ("discard part of an ordered sequence", "Bisect"),
    ("ride sharing location lookup", "Geo"),
    ("save work by reusing state", "Memo"),
    ("how to prevent a flood of traffic", "Bucket"),
    ("volcanic eruptions", None),
    ("quantum entanglement", None),
    ("pastry dough", None),
]


def evaluate(catalog, strategy):
    hits = reciprocal = discounted = correct_empty = 0
    latency = []
    for query, target in CASES:
        start = perf_counter()
        page = search(catalog, query, limit=5, strategy=strategy, cache=False)
        latency.append((perf_counter() - start) * 1000)
        ids = [item["reel_id"] for item in page["items"]]
        if target is None:
            correct_empty += int(not ids)
        elif target in ids:
            position = ids.index(target) + 1
            hits += 1
            reciprocal += 1 / position
            discounted += 1 / log2(position + 1)
    count = sum(target is not None for _, target in CASES)
    latency.sort()
    return {"hits@5": f"{hits}/{count}", "MRR@5": round(reciprocal / count, 3),
            "nDCG@5": round(discounted / count, 3), "empty": f"{correct_empty}/{len(CASES)-count}",
            "p95_ms": round(latency[ceil(.95 * len(latency)) - 1], 2), "encoder": page["search"]["semantic"]}


def run():
    with TemporaryDirectory() as root:
        catalog = local_catalog(Path(root))
        seed(catalog)
        for method in ("lexical", "semantic", "hybrid"):
            print(method, evaluate(catalog, method))
        feedback(catalog, "two people running at different speeds", "Floyd", 1)
        print("personal (one repeated query with feedback)", evaluate(catalog, "personal"))

# ReelMind · interview walkthrough

A user remembers two runners moving at different speeds. The archive contains an algorithm tutorial and a running drill. Both can match. The interesting question is how the system handles that ambiguity and how a user corrects it.

## Ninety-second demo

1. Open the synthetic showcase and search for **tortoise and hare**. Read the matching caption and the spoken context at eight seconds. Open **Test yourself**.
2. Try **paas wali cab**, then **quantum entanglement**. Point out the difference between a matched excerpt, a candidate preview and insufficient evidence.
3. Run `python main.py demo` to show the authenticated MCP walkthrough with simulated attachments. Explain that the MCP client uses the same retrieval service as the dashboard.
4. Run `python main.py benchmark`. Discuss the ambiguous running example and the cost of adding inference. The benchmark simulates one explicit correction. The shared public demo keeps confirmations in the tab.

## Design

```mermaid
flowchart TD
    UI[Private dashboard] --> R[Recall service]
    MCP[Local stdio or authenticated HTTP MCP] --> R
    UI --> A[Optional Gemini agent]
    A --> R
    A --> L[Per-request evidence ledger]
    R --> F[SQLite FTS5 and BM25]
    R --> C[Concept vectors and optional MiniLM]
    F --> H[Rank fusion and feedback]
    C --> H
    H --> P[Ranked passages]
    P --> L
    UI --> Q[Explicit analysis request]
    Q --> W[Persistent queue and up to two workers]
    W --> D[Catalog, segments and local reports]
    D --> F
    D --> C
```

The public ASGI application starts with an isolated temporary catalog. It exposes only fixed assets, health and bounded search. Its token bucket allows a burst of 20 requests and refills one per second per observed client, per process. Configure the reverse proxy to supply trustworthy client addresses when deploying. The private dashboard binds to loopback and the remote MCP server verifies bearer tokens before resolving the account catalog.

## Retrieval experiment

The fixture has 16 synthetic records, 27 questions with one designated target each, and three out-of-library questions. The target may be ambiguous. Query wording overlaps the manually curated vocabulary. Treat these results as regression checks. A generalization study needs independently labeled queries and a held-out library.

| Configuration | Target in top 5 | MRR@5 |
|---|---:|---:|
| Lexical BM25 | 15/27 | 0.481 |
| Concept vectors | 20/27 | 0.741 |
| Hybrid | 25/27 | 0.870 |
| Hybrid after one repeated query correction | 25/27 | 0.889 |
| Hybrid with optional multilingual MiniLM | 25/27 | 0.852 |

These are observed local runs. Re-run after changing the code or model. MRR averages the reciprocal of the first correct position, assigning zero for a miss in the first five. The three empty queries returned no hits in these runs. The benchmark bypasses the result cache. Embedding caches warm during execution, so its latency numbers are diagnostic. No user time savings or production throughput have been measured.

**Résumé wording** · Built a Python retrieval service shared by a web dashboard and MCP clients. Fused BM25 and concept rankings to recover 25 of 27 designated targets in the top five, up from 15 with lexical search on a synthetic regression set.

## Questions worth rehearsing

**Why combine rankings?** BM25 prioritizes lexical evidence. The concept channel compares binary label vectors with cosine similarity. Optional MiniLM computes normalized token means over overlapping text windows and takes the best window similarity above a fixed 0.48 threshold. The semantic channel uses the stronger score. Each ranked list contributes 1/(60 + position), so scores on different scales can be combined. The threshold and weights are heuristics.

**What did the model improve?** The additional encoder retrieved some semantic candidates, while the fused top-five count stayed flat and MRR decreased in this fixture. The default uses the lighter path. Dense similarity alone can suggest a candidate. Excerpt matching uses words and concepts and may still abstain.

**How does ranking learn?** A confirmation adds 0.04 and a rejection subtracts 0.04 for the normalized query. Confirmations can recover an item with no lexical hit. Among the last 200 other positive associations, similar searches can boost existing candidates once by up to 0.006 using token Jaccard overlap. The catalog limits the candidate set before boosting. Votes are reversible and scoped by account.

**How are stale results avoided?** Import, membership and evidence updates invalidate changed index rows transactionally. Revisions separate cached rankings by catalog, filters, query, strategy and model. The bounded LRU stores up to 64 rankings. Dense encoding happens outside write transactions, then the worker checks the indexed text before publishing vectors. A new model path or file modification time triggers re-encoding. The local vector scan is linear in the number of stored windows. Measure this cost before introducing approximate search.

**Can the model fabricate a citation?** Dashboard Ask Me accepts claims only with a current evidence ID and a contiguous quote from the corresponding passage. The server renders its own excerpt and timestamp. Missing or invalid claims lead to abstention. A quote can still be irrelevant or contradict an interpretation. Review entailment separately. Tool output is untrusted. The agent caps execution at five model turns, eight calls and a context character budget. Gemini failures fall back to local retrieval. External MCP clients decide how to use returned evidence.

**What happens if processing crashes?** A SQLite job row preserves state across restarts. An exclusive transaction on a separate worker file coordinates one local pool of up to two consumers while allowing catalog reads and writes. Pending work resumes on dashboard startup. Transient failures retry with backoff and jitter. Three interrupted attempts require a manual retry. A queue of 32 applies backpressure. Explicit single-post requests have priority over the two-post enrichment path. Delivery is at least once. The database and report file have distinct commit points. Each retry can repeat extraction, and the report is published by atomic replacement.

**Where does this stop scaling?** Synchronous first-use vector indexing, linear similarity scans and a single host suit a personal archive. For multiple hosts, replace the file lock with leased job claims, move evidence to shared storage, and evaluate a vector index with measured latency and recall targets. Keep the authenticated MCP service separate from the synthetic showcase.

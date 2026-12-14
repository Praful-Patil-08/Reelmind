"""Hand-authored records for the read-only demo and reproducible retrieval checks."""

SAMPLES = [
    ("Floyd", "Floyd's cycle detection in a linked list", 8,
     "Move one pointer by one node and the other by two. If they meet again there is a cycle.",
     "Constant space • linear time"),
    ("Bisect", "Binary search on ordered values", 14,
     "Compare the target with the middle value. Discard the side that cannot contain it.",
     "Logarithmic search time"),
    ("Memo", "Dynamic programming with memoization", 23,
     "Store the answer for each state in a table. Reuse it when the same state appears again.",
     "Top down recursion"),
    ("Cache", "Cache reads with Redis", 9,
     "Check memory first. On a miss, read from the database and store the result with an expiry.",
     "Cache aside pattern"),
    ("Geo", "Geospatial indexing for ride sharing", 27,
     "Group coordinates by geohash. Check the neighboring cells too, then rank by distance.",
     "Spatial index • cell boundaries"),
    ("Ground", "Grounding a RAG assistant", 18,
     "Attach a passage to each claim. If nothing supports it, say that the source is missing.",
     "Retrieval augmented generation"),
    ("Vectors", "Semantic search with embeddings", 11,
     "Encode a query and each document into vectors. Compare their directions using cosine similarity.",
     "Vector search for RAG"),
    ("Tools", "Build a bounded AI agent", 31,
     "Limit the number of tool calls. Stop the loop when its remaining budget reaches zero.",
     "Function calling and retries"),
    ("Protocol", "Discover tools with MCP", 6,
     "A client asks the server for available tools and their input schemas before invoking one.",
     "Model Context Protocol for agents"),
    ("Window", "Sliding window algorithm", 19,
     "Extend the right boundary. Move the left boundary until the window satisfies the constraint.",
     "Longest substring without repeats"),
    ("Bucket", "Rate limiting in an API", 16,
     "Each request spends a token. Refill tokens at a fixed rate up to the bucket capacity.",
     "Token bucket and Redis"),
    ("Jobs", "Reliable background jobs", 21,
     "Workers claim one task at a time. Use idempotency keys so retries can safely repeat work.",
     "Queue and retry policy"),
    ("Graph", "Breadth first traversal", 26,
     "Visit neighbors in layers using a queue. Mark a node when it enters the queue.",
     "Shortest path in unweighted graphs"),
    ("Decoy", "Running drills for beginners", 12,
     "Two people run at different speeds for one lap. Walk between intervals.",
     "Track workout"),
    ("Arrays", "Working with arrays", 10,
     "A pointer can track the start of an array as you move through the elements.",
     "Array indexing"),
    ("Data", "Database design basics", 7,
     "Keep a primary key on each table. Use a foreign key for related rows.",
     "Relational data modeling"),
]


def seed(catalog):
    posts = [{"shortcode": code, "url": f"https://www.instagram.com/reel/{code}/",
              "caption": title, "saved_timestamp": 1700000000 + index, "collection_ids": []}
             for index, (code, title, *_) in enumerate(SAMPLES)]
    catalog.import_manifest({"posts": posts, "collections": [],
                             "summary": {"files_scanned": 0, "invalid_links": 0, "duplicate_links": 0}})
    for code, _, start, text, screen in SAMPLES:
        catalog.save_knowledge(code, status="completed", transcript_text=text, ocr_text=screen,
                               segments=[{"start_s": start, "end_s": start + 6, "text": text}])

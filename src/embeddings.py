"""Optional, offline multilingual MiniLM inference and incremental passage vectors."""

from functools import lru_cache
from pathlib import Path
from threading import Lock

_build_lock = Lock()


def model_key(directory):
    root = Path(directory).resolve()
    return (root, (root / "tokenizer.json").stat().st_mtime_ns,
            (root / "onnx/model_quantized.onnx").stat().st_mtime_ns)


@lru_cache(maxsize=1)
def load(key):
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(key[0] / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>") or 0)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(key[0] / "onnx/model_quantized.onnx"),
                                   sess_options=options, providers=["CPUExecutionProvider"])
    return tokenizer, session


def encode(key, texts):
    import numpy as np

    tokenizer, session = load(key)
    tokens = tokenizer.encode_batch(texts)
    inputs = {"input_ids": np.asarray([row.ids for row in tokens], dtype=np.int64),
              "attention_mask": np.asarray([row.attention_mask for row in tokens], dtype=np.int64),
              "token_type_ids": np.asarray([row.type_ids for row in tokens], dtype=np.int64)}
    hidden = session.run(None, {arg.name: inputs[arg.name] for arg in session.get_inputs()})[0]
    mask = inputs["attention_mask"][:, :, None].astype(np.float32)
    pooled = (hidden * mask).sum(axis=1) / mask.sum(axis=1).clip(min=1)
    return pooled / np.linalg.norm(pooled, axis=1, keepdims=True).clip(min=1e-9)


@lru_cache(maxsize=128)
def query_vector(key, text):
    return encode(key, [text])[0]


def update(catalog, key):
    """Encode outside the write transaction. Recheck text before publishing."""
    import numpy as np

    with _build_lock, catalog.connect() as db:
        if db.execute("SELECT model FROM recall_index_state").fetchone()[0] == str(key):
            return
        while True:
            rows = db.execute("""SELECT s.rowid, s.terms FROM reel_search s
                LEFT JOIN recall_vectors v ON v.reel_id=s.rowid
                WHERE v.model IS NULL OR v.model<>? LIMIT 16""", (str(key),)).fetchall()
            if not rows:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    pending = db.execute("""SELECT 1 FROM reel_search s LEFT JOIN recall_vectors v
                        ON v.reel_id=s.rowid WHERE v.model IS NULL OR v.model<>? LIMIT 1""", (str(key),)).fetchone()
                    if not pending:
                        db.execute("UPDATE recall_index_state SET model=?", (str(key),))
                        db.execute("UPDATE recall_version SET revision=revision+1")
                        return
                continue
            chunks = []
            offsets = [0]
            for _, text in rows:
                chunks.extend(text[i:i + 500] for i in range(0, len(text), 400))
                offsets.append(len(chunks))
            batches = [encode(key, chunks[i:i + 16]) for i in range(0, len(chunks), 16)]
            matrix = np.concatenate(batches)
            with db:
                db.execute("BEGIN IMMEDIATE")
                for i, (rid, text) in enumerate(rows):
                    current = db.execute("SELECT terms FROM reel_search WHERE rowid=?", (rid,)).fetchone()
                    if current and current[0] == text:
                        vectors = matrix[offsets[i]:offsets[i+1]]
                        db.execute("INSERT OR REPLACE INTO recall_vectors VALUES(?,?,?)",
                                   (rid, str(key), vectors.tobytes()))


def matches(db, key, text, eligible):
    import numpy as np

    query = query_vector(key, text)
    for rid, blob in db.execute("SELECT reel_id, vectors FROM recall_vectors WHERE model=?", (str(key),)):
        if rid in eligible:
            vectors = np.frombuffer(blob, dtype=np.float32).reshape(-1, len(query))
            yield rid, float((vectors @ query).max())

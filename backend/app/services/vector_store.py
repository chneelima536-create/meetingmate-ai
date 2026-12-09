"""Persistent vector database supporting ChromaDB, FAISS, USearch, and NumPy+SQLite backends."""

import importlib.util
import json
import logging
import sqlite3
import threading
from pathlib import Path

import numpy as np

from app.core.config import get_settings

logger = logging.getLogger("meetmind.vector_store")

_STORE_LOCK = threading.RLock()
_STORE_CACHE: dict[tuple[str, str], "BaseVectorStore"] = {}


def _matches_where(metadata: dict, where: dict | None) -> bool:
    """Evaluate simple key-value or list-membership metadata filters."""
    if not where:
        return True
    for key, expected in where.items():
        actual = metadata.get(key)
        if isinstance(expected, (list, tuple, set)):
            if actual not in expected:
                return False
        else:
            if actual != expected:
                return False
    return True


class BaseVectorStore:
    """Common interface for persistent vector stores."""

    backend_name: str = "base"

    def upsert(self, records: list[dict]) -> None:
        raise NotImplementedError

    def delete_where(self, where: dict) -> None:
        raise NotImplementedError

    def query(self, embedding: list[float], top_k: int = 10, where: dict | None = None) -> list[dict]:
        raise NotImplementedError

    def list_metadata(self, where: dict | None = None) -> list[dict]:
        raise NotImplementedError


class NumPySQLiteVectorStore(BaseVectorStore):
    """Zero-C++-runtime persistent cosine-similarity vector store backed by SQLite + NumPy."""

    backend_name = "numpy_sqlite"

    def __init__(self, store_dir: Path) -> None:
        self.store_dir = store_dir
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.store_dir / "vector_store.sqlite"
        self._lock = threading.RLock()
        self._init_sqlite()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_sqlite(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vector_chunks (
                    vec_key INTEGER PRIMARY KEY AUTOINCREMENT,
                    chunk_id TEXT UNIQUE NOT NULL,
                    text TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    embedding BLOB NOT NULL
                )
                """
            )
            conn.commit()

    def upsert(self, records: list[dict]) -> None:
        if not records:
            return
        with self._lock, self._connect() as conn:
            for rec in records:
                chunk_id = str(rec["chunk_id"])
                text = str(rec["text"])
                metadata = rec.get("metadata") or {}
                vec = np.asarray(rec["embedding"], dtype=np.float32)
                norm = float(np.linalg.norm(vec))
                if norm > 0:
                    vec = vec / norm
                emb_bytes = vec.tobytes()
                meta_json = json.dumps(metadata, ensure_ascii=False)

                existing = conn.execute(
                    "SELECT vec_key FROM vector_chunks WHERE chunk_id = ?", (chunk_id,)
                ).fetchone()
                if existing is not None:
                    conn.execute(
                        "UPDATE vector_chunks SET text = ?, metadata_json = ?, embedding = ? WHERE vec_key = ?",
                        (text, meta_json, emb_bytes, int(existing["vec_key"])),
                    )
                else:
                    conn.execute(
                        "INSERT INTO vector_chunks (chunk_id, text, metadata_json, embedding) VALUES (?, ?, ?, ?)",
                        (chunk_id, text, meta_json, emb_bytes),
                    )
            conn.commit()

    def delete_where(self, where: dict) -> None:
        if not where:
            return
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT vec_key, metadata_json FROM vector_chunks").fetchall()
            to_delete = [
                int(r["vec_key"])
                for r in rows
                if _matches_where(json.loads(r["metadata_json"]), where)
            ]
            if not to_delete:
                return
            placeholders = ",".join("?" for _ in to_delete)
            conn.execute(f"DELETE FROM vector_chunks WHERE vec_key IN ({placeholders})", to_delete)
            conn.commit()

    def query(self, embedding: list[float], top_k: int = 10, where: dict | None = None) -> list[dict]:
        qvec = np.asarray(embedding, dtype=np.float32)
        norm = float(np.linalg.norm(qvec))
        if norm > 0:
            qvec = qvec / norm

        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT chunk_id, text, metadata_json, embedding FROM vector_chunks"
            ).fetchall()

        if not rows:
            return []

        filtered_rows = []
        vecs = []
        for r in rows:
            meta = json.loads(r["metadata_json"])
            if not _matches_where(meta, where):
                continue
            vec = np.frombuffer(r["embedding"], dtype=np.float32)
            if vec.shape[0] != qvec.shape[0]:
                continue
            filtered_rows.append((r["chunk_id"], r["text"], meta))
            vecs.append(vec)

        if not vecs:
            return []

        matrix = np.vstack(vecs)
        scores = matrix @ qvec
        order = np.argsort(-scores)[:top_k]

        results: list[dict] = []
        for idx in order:
            cid, text, meta = filtered_rows[int(idx)]
            sim = max(0.0, min(1.0, float(scores[int(idx)])))
            results.append(
                {
                    "chunk_id": cid,
                    "text": text,
                    "metadata": meta,
                    "score": round(sim, 4),
                }
            )
        return results

    def list_metadata(self, where: dict | None = None) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT chunk_id, text, metadata_json FROM vector_chunks").fetchall()
        out: list[dict] = []
        for row in rows:
            meta = json.loads(row["metadata_json"])
            if _matches_where(meta, where):
                out.append({"chunk_id": row["chunk_id"], "text": row["text"], "metadata": meta})
        return out


class USearchPersistentStore(NumPySQLiteVectorStore):
    """Persistent HNSW vector database powered by USearch + SQLite metadata."""

    backend_name = "usearch"

    def __init__(self, store_dir: Path) -> None:
        super().__init__(store_dir)
        self.index_path = self.store_dir / "hnsw.usearch"
        self._index = None
        self._ndim: int | None = None
        self._load_or_rebuild_index()

    def _create_index(self, ndim: int):
        from usearch.index import Index, MetricKind

        return Index(ndim=ndim, metric=MetricKind.Cos, dtype="f32")

    def _load_or_rebuild_index(self, force_rebuild: bool = False) -> None:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT vec_key, embedding FROM vector_chunks ORDER BY vec_key ASC"
            ).fetchall()
            if not rows:
                self._index = None
                self._ndim = None
                if self.index_path.is_file():
                    self.index_path.unlink(missing_ok=True)
                return

            first_vec = np.frombuffer(rows[0]["embedding"], dtype=np.float32)
            ndim = int(first_vec.shape[0])
            self._ndim = ndim

            if not force_rebuild and self.index_path.is_file():
                try:
                    loaded_idx = self._create_index(ndim)
                    loaded_idx.load(str(self.index_path))
                    if len(loaded_idx) == len(rows):
                        self._index = loaded_idx
                        return
                except Exception as exc:
                    logger.warning("Rebuilding USearch index from SQLite after load error: %s", exc)

            idx = self._create_index(ndim)
            keys = np.array([int(r["vec_key"]) for r in rows], dtype=np.uint64)
            vecs = np.vstack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
            idx.add(keys, vecs)
            idx.save(str(self.index_path))
            self._index = idx

    def _save_index(self) -> None:
        if self._index is not None:
            self._index.save(str(self.index_path))
        elif self.index_path.is_file():
            self.index_path.unlink(missing_ok=True)

    def upsert(self, records: list[dict]) -> None:
        super().upsert(records)
        if not records:
            return
        with self._lock:
            self._index = None
            self._load_or_rebuild_index(force_rebuild=True)

    def delete_where(self, where: dict) -> None:
        super().delete_where(where)
        with self._lock:
            self._index = None
            self._load_or_rebuild_index(force_rebuild=True)

    def query(self, embedding: list[float], top_k: int = 10, where: dict | None = None) -> list[dict]:
        with self._lock:
            if self._index is None or len(self._index) == 0:
                return []

            qvec = np.asarray(embedding, dtype=np.float32)
            norm = float(np.linalg.norm(qvec))
            if norm > 0:
                qvec = qvec / norm

            total = len(self._index)
            search_k = min(total, max(top_k * 5, 30) if where else top_k)
            matches = self._index.search(qvec, search_k)
            keys = [int(k) for k in matches.keys]
            dists = [float(d) for d in matches.distances]
            if not keys:
                return []

            with self._connect() as conn:
                placeholders = ",".join("?" for _ in keys)
                rows = conn.execute(
                    f"SELECT vec_key, chunk_id, text, metadata_json FROM vector_chunks WHERE vec_key IN ({placeholders})",
                    keys,
                ).fetchall()
                row_map = {int(r["vec_key"]): r for r in rows}

            results: list[dict] = []
            for key, dist in zip(keys, dists):
                row = row_map.get(key)
                if row is None:
                    continue
                meta = json.loads(row["metadata_json"])
                if not _matches_where(meta, where):
                    continue
                similarity = max(0.0, min(1.0, 1.0 - dist))
                results.append(
                    {
                        "chunk_id": row["chunk_id"],
                        "text": row["text"],
                        "metadata": meta,
                        "score": round(similarity, 4),
                    }
                )
                if len(results) >= top_k:
                    break
            return results


class ChromaPersistentStore(BaseVectorStore):
    """Optional ChromaDB persistent vector store adapter (used when chromadb is available)."""

    backend_name = "chromadb"

    def __init__(self, store_dir: Path) -> None:
        import chromadb

        store_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(store_dir))
        self._collection = self._client.get_or_create_collection(
            name="meetmind_knowledge",
            metadata={"hnsw:space": "cosine"},
        )

    def upsert(self, records: list[dict]) -> None:
        if not records:
            return
        self._collection.upsert(
            ids=[str(r["chunk_id"]) for r in records],
            documents=[str(r["text"]) for r in records],
            embeddings=[list(r["embedding"]) for r in records],
            metadatas=[
                {k: v for k, v in (r.get("metadata") or {}).items() if v is not None}
                for r in records
            ],
        )

    def delete_where(self, where: dict) -> None:
        if where:
            self._collection.delete(where=where)

    def query(self, embedding: list[float], top_k: int = 10, where: dict | None = None) -> list[dict]:
        count = self._collection.count()
        if count == 0:
            return []
        kwargs: dict = {
            "query_embeddings": [list(embedding)],
            "n_results": min(count, top_k),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where
        res = self._collection.query(**kwargs)
        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        out: list[dict] = []
        for cid, doc, meta, dist in zip(ids, docs, metas, dists):
            sim = max(0.0, min(1.0, 1.0 - float(dist)))
            out.append({"chunk_id": cid, "text": doc, "metadata": meta or {}, "score": round(sim, 4)})
        return out

    def list_metadata(self, where: dict | None = None) -> list[dict]:
        res = self._collection.get(where=where, include=["documents", "metadatas"])
        ids = res.get("ids") or []
        docs = res.get("documents") or []
        metas = res.get("metadatas") or []
        return [
            {"chunk_id": cid, "text": doc, "metadata": meta or {}}
            for cid, doc, meta in zip(ids, docs, metas)
        ]


def _can_import_usearch() -> bool:
    try:
        from usearch.index import Index  # noqa: F401
        return True
    except Exception:
        return False


def _resolve_backend_name(requested: str) -> str:
    req = (requested or "auto").strip().lower()
    if req == "chromadb" and importlib.util.find_spec("chromadb") is not None:
        return "chromadb"
    if req == "usearch" and _can_import_usearch():
        return "usearch"
    if req == "auto":
        if importlib.util.find_spec("chromadb") is not None:
            return "chromadb"
        if _can_import_usearch():
            return "usearch"
    return "numpy_sqlite"


def get_vector_store() -> BaseVectorStore:
    """Return process-cached persistent vector store instance for configured path & backend."""
    settings = get_settings()
    store_dir = Path(settings.CHROMA_DB_PATH).resolve()
    backend = _resolve_backend_name(settings.VECTOR_DB_BACKEND)
    cache_key = (backend, str(store_dir))

    with _STORE_LOCK:
        cached = _STORE_CACHE.get(cache_key)
        if cached is not None:
            return cached
        if backend == "chromadb":
            store: BaseVectorStore = ChromaPersistentStore(store_dir)
        elif backend == "usearch":
            store = USearchPersistentStore(store_dir)
        else:
            store = NumPySQLiteVectorStore(store_dir)
        _STORE_CACHE[cache_key] = store
        return store


def clear_vector_store_cache() -> None:
    """Clear cached vector store instances (useful for isolated tests)."""
    with _STORE_LOCK:
        _STORE_CACHE.clear()

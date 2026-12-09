"""Hugging Face embedding service with local SentenceTransformer, HF Inference API, and offline fallback."""

import logging
import threading

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer

from app.core.config import get_settings

logger = logging.getLogger("meetmind.embeddings")

_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, object] = {}
_LOCAL_ST_UNAVAILABLE: bool = False

_FALLBACK_DIM = 384
_CHAR_VECTORIZER = HashingVectorizer(
    n_features=_FALLBACK_DIM,
    analyzer="char_wb",
    ngram_range=(2, 4),
    alternate_sign=False,
    norm=None,
)
_WORD_VECTORIZER = HashingVectorizer(
    n_features=_FALLBACK_DIM,
    analyzer="word",
    ngram_range=(1, 2),
    alternate_sign=False,
    norm=None,
)


def get_embedding_model_name() -> str:
    """Return configured Hugging Face embedding model identifier (plus active runtime mode)."""
    return get_settings().HF_EMBEDDING_MODEL.strip()


def _try_load_local_sentence_transformer(model_name: str):
    global _LOCAL_ST_UNAVAILABLE
    if _LOCAL_ST_UNAVAILABLE:
        return None
    with _MODEL_LOCK:
        if _LOCAL_ST_UNAVAILABLE:
            return None
        cached = _MODEL_CACHE.get(model_name)
        if cached is not None:
            return cached
        try:
            from sentence_transformers import SentenceTransformer

            logger.info("Loading local Hugging Face SentenceTransformer: %s", model_name)
            model = SentenceTransformer(model_name)
            _MODEL_CACHE[model_name] = model
            return model
        except Exception as exc:
            logger.warning(
                "Local SentenceTransformer unavailable (%s). Using Hugging Face API / scikit-learn fallback.",
                exc,
            )
            _LOCAL_ST_UNAVAILABLE = True
            return None


def _try_hf_inference_embeddings(texts: list[str], model_name: str) -> list[list[float]] | None:
    settings = get_settings()
    token = settings.HF_API_TOKEN.strip()
    if not token:
        return None
    try:
        from huggingface_hub import InferenceClient

        client = InferenceClient(token=token, timeout=30.0)
        vectors: list[list[float]] = []
        for text in texts:
            raw = client.feature_extraction(text, model=model_name)
            arr = np.asarray(raw, dtype=np.float32)
            if arr.ndim == 2:
                arr = arr.mean(axis=0)
            elif arr.ndim > 2:
                arr = arr.reshape(-1, arr.shape[-1]).mean(axis=0)
            norm = float(np.linalg.norm(arr))
            if norm > 0:
                arr = arr / norm
            vectors.append(arr.tolist())
        return vectors
    except Exception as exc:
        logger.warning("Hugging Face Inference API embedding failed (%s); falling back locally.", exc)
        return None


def _fallback_hash_embeddings(texts: list[str]) -> list[list[float]]:
    """Deterministic L2-normalized hybrid word + char-ngram embeddings (works offline across scripts)."""
    char_mat = _CHAR_VECTORIZER.transform(texts).toarray().astype(np.float32)
    word_mat = _WORD_VECTORIZER.transform(texts).toarray().astype(np.float32)
    combined = char_mat + (1.5 * word_mat)
    norms = np.linalg.norm(combined, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    normalized = combined / norms
    return normalized.tolist()


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Compute L2-normalized dense embeddings for a list of documents."""
    if not texts:
        return []
    model_name = get_embedding_model_name()

    local_model = _try_load_local_sentence_transformer(model_name)
    if local_model is not None:
        vectors = local_model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [vec.tolist() if hasattr(vec, "tolist") else list(vec) for vec in vectors]

    hf_vectors = _try_hf_inference_embeddings(texts, model_name)
    if hf_vectors is not None:
        return hf_vectors

    return _fallback_hash_embeddings(texts)


def embed_query(text: str) -> list[float]:
    """Compute L2-normalized embedding for a single search query or user question."""
    vectors = embed_texts([text])
    return vectors[0] if vectors else []

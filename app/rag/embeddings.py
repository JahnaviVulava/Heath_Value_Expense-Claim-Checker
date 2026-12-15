"""Lazy CPU embedding adapter; model weights must be installed explicitly by an operator."""

from functools import lru_cache


@lru_cache(maxsize=2)
def _load_model(model_name: str):
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        raise RuntimeError("Policy embeddings require sentence-transformers; install the documented optional AI dependencies.") from None
    try:
        # local_files_only prevents surprise network downloads during API requests.
        return SentenceTransformer(model_name, device="cpu", local_files_only=True)
    except Exception:
        raise RuntimeError("The configured local embedding model is unavailable; download it explicitly before ingestion.") from None


def embed_texts(texts: list[str], model_name: str) -> list[bytes]:
    if not texts:
        return []
    try:
        import numpy as np
    except ImportError:
        raise RuntimeError("Policy embeddings require NumPy.") from None
    model = _load_model(model_name)
    try:
        vectors = model.encode(texts, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
    except Exception:
        raise RuntimeError("Local policy embedding failed.") from None
    array = np.asarray(vectors, dtype="<f4")
    if array.ndim != 2 or array.shape[0] != len(texts) or not np.isfinite(array).all():
        raise RuntimeError("The embedding model returned invalid vectors.")
    return [np.ascontiguousarray(vector, dtype="<f4").tobytes() for vector in array]


def embed_query(text: str, model_name: str) -> bytes:
    return embed_texts([text], model_name)[0]

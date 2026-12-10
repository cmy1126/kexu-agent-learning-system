"""Optional local embedding provider.

The dependency is loaded lazily so deployments without ML packages keep using
the lexical RAG path. Configure KEXU_EMBEDDING_MODEL to enable it.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import List, Optional

@lru_cache(maxsize=1)
def _model():
    model_name = os.getenv("KEXU_EMBEDDING_MODEL", "").strip()
    if not model_name:
        return None
    try:
        from sentence_transformers import SentenceTransformer
        return SentenceTransformer(model_name)
    except Exception:
        return None

def embedding_status() -> dict:
    model_name = os.getenv("KEXU_EMBEDDING_MODEL", "").strip()
    model = _model()
    return {"enabled": bool(model), "model": model_name or None, "backend": "sentence-transformers" if model else "lexical"}

def encode(text: str) -> Optional[List[float]]:
    model = _model()
    if model is None:
        return None
    vector = model.encode(text or "", normalize_embeddings=True)
    return [round(float(value), 7) for value in vector.tolist()]

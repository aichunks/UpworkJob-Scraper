"""Transformer-based text embeddings for job summaries."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin

DEFAULT_TRANSFORMER_MODEL = "all-MiniLM-L6-v2"

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_HF_CACHE = _PROJECT_ROOT / "models" / "hf_cache"
_HF_CACHE.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("HF_HOME", str(_HF_CACHE))
os.environ.setdefault("SENTENCE_TRANSFORMERS_HOME", str(_HF_CACHE))


class SentenceEmbeddingEncoder(BaseEstimator, TransformerMixin):
    """Sklearn-compatible wrapper around a frozen SentenceTransformer model."""

    def __init__(self, model_name: str = DEFAULT_TRANSFORMER_MODEL, batch_size: int = 32):
        self.model_name = model_name
        self.batch_size = batch_size

    def fit(self, X, y=None):
        from sentence_transformers import SentenceTransformer

        self.model_ = SentenceTransformer(self.model_name, cache_folder=str(_HF_CACHE), device="cpu")
        return self

    def transform(self, X):
        texts = self._extract_texts(X)
        embeddings = self.model_.encode(
            texts,
            batch_size=self.batch_size,
            show_progress_bar=False,
            convert_to_numpy=True,
            normalize_embeddings=True,
        )
        return np.asarray(embeddings, dtype=np.float32)

    @staticmethod
    def _extract_texts(X) -> list[str]:
        if hasattr(X, "iloc"):
            return X.iloc[:, 0].fillna("").astype(str).tolist()
        if isinstance(X, np.ndarray):
            if X.ndim == 1:
                return [str(value) for value in X]
            return [str(value) for value in X[:, 0]]
        return [str(row[0] if isinstance(row, (list, tuple)) else row) for row in X]

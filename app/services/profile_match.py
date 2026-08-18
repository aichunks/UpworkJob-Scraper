"""Cosine similarity between the freelancer profile and each job posting.

The profile lives in ProfileDescription.md and is re-embedded on every sync so
edits to it take effect immediately. Job embeddings are cached in the DB keyed
by a hash of the job text, so unchanged jobs are never re-encoded.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

import numpy as np
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from app.models import Job

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
PROFILE_PATH = PROJECT_ROOT / "ProfileDescription.md"

# Job fields combined into the single text that gets embedded.
_JOB_TEXT_FIELDS = ("title", "skills", "category", "subcategory", "description")

_MAX_DESCRIPTION_CHARS = 4000

_encoder = None


def _get_encoder():
    """Load the sentence-transformer once per process."""
    global _encoder
    if _encoder is None:
        from ml.text_encoder import DEFAULT_TRANSFORMER_MODEL, _HF_CACHE
        from sentence_transformers import SentenceTransformer

        _encoder = SentenceTransformer(
            DEFAULT_TRANSFORMER_MODEL, cache_folder=str(_HF_CACHE), device="cpu"
        )
    return _encoder


def read_profile_text() -> str:
    if not PROFILE_PATH.exists():
        raise FileNotFoundError(f"Profile file not found: {PROFILE_PATH}")
    content = PROFILE_PATH.read_text(encoding="utf-8").strip()
    if not content:
        raise ValueError(f"Profile file is empty: {PROFILE_PATH}")
    return content


def build_job_text(job: Job) -> str:
    """Combine the job's text fields into one string for embedding."""
    parts: list[str] = []
    for field in _JOB_TEXT_FIELDS:
        value = getattr(job, field, None)
        if not value:
            continue
        value = str(value).strip()
        if field == "description" and len(value) > _MAX_DESCRIPTION_CHARS:
            value = value[:_MAX_DESCRIPTION_CHARS]
        if value:
            parts.append(value)
    return "\n".join(parts)


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


def _encode(texts: list[str]) -> np.ndarray:
    """Encode to L2-normalized vectors, so cosine similarity is a dot product."""
    encoder = _get_encoder()
    vectors = encoder.encode(
        texts,
        batch_size=32,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )
    return np.asarray(vectors, dtype=np.float32)


def embed_profile() -> np.ndarray:
    """Embed the profile fresh — never cached, so profile edits apply at once."""
    return _encode([read_profile_text()])[0]


def _to_score(similarity: float) -> float:
    """Map cosine similarity to a 0-100 score.

    all-MiniLM-L6-v2 cosine values for related text sit roughly in 0..0.7, and
    negatives are meaningless here, so clamp at 0 and keep the raw ratio.
    """
    return round(max(0.0, min(1.0, float(similarity))) * 100, 1)


def compute_profile_match(
    db: Session,
    *,
    only_missing: bool = False,
    batch_size: int = 256,
    progress: bool = False,
) -> dict:
    """Score jobs against the current profile.

    only_missing=True scores only jobs that have no score yet, which is the
    cheap path to run after a scrape. A full run re-scores everything, which is
    what the resync button needs after the profile text changes.
    """
    profile_vec = embed_profile()

    query = db.query(Job)
    if only_missing:
        query = query.filter(Job.profile_match_score.is_(None))

    jobs = query.order_by(Job.id).all()
    stats = {"total": len(jobs), "encoded": 0, "reused": 0, "updated": 0, "skipped": 0}
    if not jobs:
        return stats

    now = datetime.utcnow()
    pending: list[tuple[int, str, str]] = []

    def flush(batch: list[tuple[int, str, str]]) -> None:
        """Embed a batch of job texts and write their similarity scores."""
        if not batch:
            return
        vectors = _encode([item[1] for item in batch])
        stats["encoded"] += len(batch)
        for (job_id, _, digest), vector in zip(batch, vectors):
            score = _to_score(float(np.dot(profile_vec, vector)))
            db.execute(
                sql_text(
                    "UPDATE jobs SET profile_match_score = :score, "
                    "profile_match_hash = :hash, profile_match_at = :at, "
                    "profile_match_vector = :vector WHERE id = :id"
                ),
                {
                    "score": score,
                    "hash": digest,
                    "at": now,
                    "vector": vector.tobytes(),
                    "id": job_id,
                },
            )
            stats["updated"] += 1
        db.commit()

    for job in jobs:
        job_text = build_job_text(job)
        if not job_text:
            stats["skipped"] += 1
            continue
        digest = _hash_text(job_text)

        # Job text unchanged: reuse the stored vector and only redo the cheap
        # dot product against the freshly embedded profile.
        if job.profile_match_hash == digest and job.profile_match_vector:
            vector = np.frombuffer(job.profile_match_vector, dtype=np.float32)
            if vector.size:
                score = _to_score(float(np.dot(profile_vec, vector)))
                db.execute(
                    sql_text(
                        "UPDATE jobs SET profile_match_score = :score, "
                        "profile_match_at = :at WHERE id = :id"
                    ),
                    {"score": score, "at": now, "id": job.id},
                )
                stats["reused"] += 1
                stats["updated"] += 1
                continue

        pending.append((job.id, job_text, digest))
        if len(pending) >= batch_size:
            flush(pending)
            db.commit()
            if progress:
                print(f"  scored {stats['updated']}/{stats['total']}")
            pending = []

    flush(pending)
    db.commit()
    if progress:
        print(f"  scored {stats['updated']}/{stats['total']}")
    return stats

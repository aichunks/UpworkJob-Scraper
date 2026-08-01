"""Apply the trained classifier to jobs in the database."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import Job
from ml.features import job_to_record
from ml.predict import load_model, predict_records
from ml.train import DEFAULT_MODEL_PATH

logger = logging.getLogger(__name__)


def resolve_model_path(model_path: Path | None = None) -> Path:
    path = model_path or DEFAULT_MODEL_PATH
    return path.resolve()


def load_classifier_model(model_path: Path | None = None):
    """Load the sklearn pipeline once per scrape run."""
    resolved_path = resolve_model_path(model_path)
    if not resolved_path.exists():
        return None, resolved_path, f"ML model not found at {resolved_path}. Run: python train_classifier.py"
    try:
        return load_model(resolved_path), resolved_path, None
    except Exception as exc:
        msg = f"ML model failed to load: {exc}"
        logger.exception(msg)
        return None, resolved_path, msg


def classify_jobs(
    db: Session,
    job_ids: list[int] | None = None,
    *,
    only_without_human_label: bool = True,
    model_path: Path | None = None,
    model=None,
) -> tuple[int, str | None]:
    """Run ML classification and save results to ml_label columns.

    Returns (count_updated, error_message).
    """
    resolved_path = resolve_model_path(model_path)
    if model is None:
        if not resolved_path.exists():
            msg = f"ML model not found at {resolved_path}. Run: python train_classifier.py"
            logger.warning(msg)
            return 0, msg
    elif model is not None and not resolved_path.exists():
        resolved_path = DEFAULT_MODEL_PATH

    query = db.query(Job)
    if job_ids is not None:
        if not job_ids:
            return 0, None
        query = query.filter(Job.id.in_(job_ids))
    if only_without_human_label:
        query = query.filter(Job.bid_label.is_(None))

    jobs = query.all()
    if not jobs:
        return 0, None

    try:
        records = [job_to_record(job) for job in jobs]
        predictions = predict_records(records, model_path=resolved_path, model=model)
    except Exception as exc:
        msg = f"ML classification failed: {exc}"
        logger.exception(msg)
        return 0, msg

    now = datetime.utcnow()
    job_by_id = {job.id: job for job in jobs}
    updated = 0
    for prediction in predictions:
        job = job_by_id.get(prediction["job_id"])
        if not job:
            continue
        job.ml_label = prediction["prediction"]
        job.ml_bid_probability = prediction["bid_probability"]
        job.ml_label_at = now
        updated += 1

    if updated:
        db.commit()

    return updated, None

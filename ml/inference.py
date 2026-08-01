"""ML inference during scrape and on demand."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Job
from ml.classifier_service import classify_jobs, load_classifier_model
from ml.features import job_to_record
from ml.predict import predict_records

logger = logging.getLogger(__name__)


@dataclass
class InferenceResult:
    classified: int = 0
    error: str | None = None
    predictions: list[dict] = field(default_factory=list)


class ScrapeInferenceRunner:
    """Load model once, run inference on each scrape batch."""

    def __init__(self):
        self.model, self.model_path, self.error = load_classifier_model()
        self.total_classified = 0
        self.last_predictions: list[dict] = []

    @property
    def ready(self) -> bool:
        return self.model is not None

    def infer_job_ids(self, db: Session, job_ids: list[int]) -> InferenceResult:
        if not self.ready:
            return InferenceResult(classified=0, error=self.error)

        unique_ids = sorted(set(job_ids))
        if not unique_ids:
            return InferenceResult()

        count, err = classify_jobs(
            db,
            job_ids=unique_ids,
            only_without_human_label=True,
            model=self.model,
        )
        self.total_classified += count
        if err:
            self.error = err
            logger.error("Scrape inference error: %s", err)

        jobs = db.query(Job).filter(Job.id.in_(unique_ids)).all()
        predictions = [
            {
                "job_id": job.id,
                "title": job.title,
                "ml_label": job.ml_label,
                "ml_bid_probability": job.ml_bid_probability,
            }
            for job in jobs
            if job.ml_label is not None
        ]
        self.last_predictions = predictions
        logger.info("ML inference: classified %s job(s) in batch", count)
        return InferenceResult(classified=count, error=err, predictions=predictions)

    def infer_single_job(self, db: Session, job: Job) -> InferenceResult:
        if job.bid_label is not None:
            return InferenceResult()
        if not job.id:
            return InferenceResult()
        return self.infer_job_ids(db, [job.id])


def run_batch_inference(db: Session, job_ids: list[int] | None = None) -> InferenceResult:
    """Run inference outside scrape (CLI or API)."""
    runner = ScrapeInferenceRunner()
    if not runner.ready:
        return InferenceResult(error=runner.error)
    if job_ids is None:
        jobs = db.query(Job).filter(Job.bid_label.is_(None)).all()
        job_ids = [job.id for job in jobs]
    return runner.infer_job_ids(db, job_ids)


def preview_predictions(records: list[dict], model=None) -> list[dict]:
    """Inference without saving to DB (debug)."""
    return predict_records(records, model=model)

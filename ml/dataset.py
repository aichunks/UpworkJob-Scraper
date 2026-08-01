"""Load labeled jobs from the local database."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Job
from ml.features import job_to_record


def load_labeled_jobs(db: Session | None = None) -> tuple[list[dict], list[str]]:
    """Return feature records and human labels (bid_label) for training.

    The classifier stays binary. "i_bid" (a proposal was actually submitted) is a
    stronger form of "bid", so it collapses into the bid class here — otherwise
    every job you really bid on would drop out of training entirely.
    """
    own_session = db is None
    if own_session:
        db = SessionLocal()

    try:
        jobs = (
            db.query(Job)
            .filter(Job.bid_label.in_(["bid", "not_bid", "i_bid"]))
            .order_by(Job.bid_labeled_at.asc().nullslast(), Job.id.asc())
            .all()
        )
        records = [job_to_record(job) for job in jobs]
        labels = ["bid" if job.bid_label == "i_bid" else job.bid_label for job in jobs]
        return records, labels
    finally:
        if own_session:
            db.close()


def load_hire_labeled_jobs(db: Session | None = None) -> tuple[list[dict], list[str]]:
    """Return feature records and hire outcome labels (hired / not_hired).

    Drops total_hired from features so the label is not leaked into training.
    """
    own_session = db is None
    if own_session:
        db = SessionLocal()

    try:
        jobs = (
            db.query(Job)
            .filter(Job.hire_label.in_(["hired", "not_hired"]))
            .order_by(Job.hire_labeled_at.asc().nullslast(), Job.id.asc())
            .all()
        )
        records = []
        for job in jobs:
            record = job_to_record(job)
            record["total_hired"] = 0.0
            records.append(record)
        labels = [job.hire_label for job in jobs]
        return records, labels
    finally:
        if own_session:
            db.close()


def load_bid_outcome_jobs(
    db: Session | None = None, positive: tuple[str, ...] = ("replied", "interviewed", "offer", "completed")
) -> tuple[list[dict], list[str]]:
    """Return feature records and converted/not_converted labels for jobs actually bid.

    Ground truth for "was bidding on this worth it?", as opposed to load_labeled_jobs()
    which only captures intent. Needs a decent number of i_bid jobs with outcomes
    recorded before it is worth training on.
    """
    own_session = db is None
    if own_session:
        db = SessionLocal()

    try:
        jobs = (
            db.query(Job)
            .filter(Job.bid_label == "i_bid", Job.bid_outcome.isnot(None))
            .order_by(Job.bid_outcome_at.asc().nullslast(), Job.id.asc())
            .all()
        )
        records = [job_to_record(job) for job in jobs]
        labels = ["converted" if job.bid_outcome in positive else "not_converted" for job in jobs]
        return records, labels
    finally:
        if own_session:
            db.close()


def load_unlabeled_jobs(db: Session | None = None, limit: int | None = None) -> list[dict]:
    """Return feature records for jobs without a bid label."""
    own_session = db is None
    if own_session:
        db = SessionLocal()

    try:
        query = db.query(Job).filter(Job.bid_label.is_(None)).order_by(Job.published_at.desc())
        if limit is not None:
            query = query.limit(limit)
        jobs = query.all()
        return [job_to_record(job) for job in jobs]
    finally:
        if own_session:
            db.close()

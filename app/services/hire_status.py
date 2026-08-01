"""Refresh hire status on old scraped jobs and write hire_label for training.

Only touches hire-related columns (total_hired, hire_checked_at, hire_detected_at,
hire_label, hire_labeled_at). Does not change scraped_at, bid labels, or ML fields.

Safety:
- Default cooldown between rechecks of the same job
- Default batch limit per run
- Delay between API calls
- Never-checked / oldest hire_checked_at first so re-runs rotate fairly
- Stops immediately on rate limit / Cloudflare
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import Job
from app.upwork.auth import UpworkAuth
from app.upwork.client import UpworkAPIError, UpworkClient, UpworkCloudflareError, UpworkRateLimitError


@dataclass
class HireRefreshStats:
    candidates: int = 0
    checked: int = 0
    updated_hired: int = 0
    still_zero: int = 0
    labeled_hired: int = 0
    labeled_not_hired: int = 0
    missing: int = 0
    backfilled_local: int = 0
    stopped_early: str | None = None


def _job_lookup_ids(job: Job) -> list[str]:
    ids: list[str] = []
    if job.upwork_id:
        ids.append(str(job.upwork_id))
    if job.ciphertext and str(job.ciphertext) not in ids:
        ids.append(str(job.ciphertext))
    return ids


def _job_age_anchor(job: Job) -> datetime | None:
    return job.published_at or job.created_at_upwork or job.first_seen_at


def _apply_hire_label(
    *,
    total_hired: int,
    previous_label: str | None,
    age_anchor: datetime | None,
    not_hired_after_days: float,
    now: datetime,
) -> tuple[str | None, bool]:
    """Return (label, changed). hired wins; not_hired only after age threshold."""
    if total_hired > 0:
        if previous_label != "hired":
            return "hired", True
        return "hired", False

    if age_anchor is None:
        return previous_label, False

    if (now - age_anchor) >= timedelta(days=not_hired_after_days):
        if previous_label != "not_hired":
            return "not_hired", True
        return "not_hired", False

    return previous_label, False


def _write_hire_fields(
    db: Session,
    job_id: int,
    *,
    total_hired: int | None = None,
    hire_checked_at: datetime | None = None,
    hire_detected_at: datetime | None = None,
    hire_label: str | None = None,
    hire_labeled_at: datetime | None = None,
    set_hire_detected: bool = False,
    set_hire_label: bool = False,
) -> None:
    """Update only hire columns via SQL so scraped_at / other fields stay untouched."""
    sets: list[str] = []
    params: dict = {"job_id": job_id}

    if total_hired is not None:
        sets.append("total_hired = :total_hired")
        params["total_hired"] = total_hired
    if hire_checked_at is not None:
        sets.append("hire_checked_at = :hire_checked_at")
        params["hire_checked_at"] = hire_checked_at
    if set_hire_detected and hire_detected_at is not None:
        sets.append("hire_detected_at = :hire_detected_at")
        params["hire_detected_at"] = hire_detected_at
    if set_hire_label:
        sets.append("hire_label = :hire_label")
        sets.append("hire_labeled_at = :hire_labeled_at")
        params["hire_label"] = hire_label
        params["hire_labeled_at"] = hire_labeled_at

    if not sets:
        return

    db.execute(text(f"UPDATE jobs SET {', '.join(sets)} WHERE id = :job_id"), params)


def backfill_hired_labels(db: Session, *, not_hired_after_days: float | None = None) -> int:
    """Label jobs that already have total_hired > 0 — no Upwork API calls."""
    settings = get_settings()
    threshold = (
        not_hired_after_days
        if not_hired_after_days is not None
        else settings.hire_not_hired_after_days
    )
    now = datetime.utcnow()
    count = 0

    jobs = (
        db.query(Job)
        .filter(Job.total_hired.isnot(None), Job.total_hired > 0)
        .filter(or_(Job.hire_label.is_(None), Job.hire_label != "hired"))
        .all()
    )
    for job in jobs:
        label, changed = _apply_hire_label(
            total_hired=int(job.total_hired or 0),
            previous_label=job.hire_label,
            age_anchor=_job_age_anchor(job),
            not_hired_after_days=threshold,
            now=now,
        )
        if changed:
            _write_hire_fields(
                db,
                job.id,
                hire_label=label,
                hire_labeled_at=now,
                set_hire_label=True,
            )
            count += 1

    if count:
        db.commit()
    return count


def select_jobs_for_hire_check(
    db: Session,
    *,
    limit: int,
    cooldown_hours: float,
    min_job_age_days: float,
) -> list[Job]:
    """Zero/null hire jobs past min age, outside cooldown, oldest check first."""
    now = datetime.utcnow()
    query = db.query(Job).filter(or_(Job.total_hired.is_(None), Job.total_hired == 0))

    if min_job_age_days > 0:
        age_cutoff = now - timedelta(days=min_job_age_days)
        query = query.filter(
            or_(
                and_(Job.published_at.isnot(None), Job.published_at <= age_cutoff),
                and_(
                    Job.published_at.is_(None),
                    Job.created_at_upwork.isnot(None),
                    Job.created_at_upwork <= age_cutoff,
                ),
                and_(
                    Job.published_at.is_(None),
                    Job.created_at_upwork.is_(None),
                    Job.first_seen_at <= age_cutoff,
                ),
            )
        )

    if cooldown_hours > 0:
        cooldown_cutoff = now - timedelta(hours=cooldown_hours)
        query = query.filter(
            or_(Job.hire_checked_at.is_(None), Job.hire_checked_at < cooldown_cutoff)
        )

    # Never checked first, then oldest last-check — recently checked stay at the end
    return (
        query.order_by(Job.hire_checked_at.asc().nulls_first(), Job.id.asc())
        .limit(limit)
        .all()
    )


def refresh_job_hires(
    db: Session,
    *,
    limit: int | None = None,
    delay_seconds: float | None = None,
    cooldown_hours: float | None = None,
    min_job_age_days: float | None = None,
    not_hired_after_days: float | None = None,
    dry_run: bool = False,
    only_increase: bool = True,
    settings: Settings | None = None,
) -> HireRefreshStats:
    settings = settings or get_settings()
    limit = settings.hire_check_default_limit if limit is None else limit
    delay_seconds = (
        settings.hire_check_delay_seconds if delay_seconds is None else delay_seconds
    )
    cooldown_hours = (
        settings.hire_check_cooldown_hours if cooldown_hours is None else cooldown_hours
    )
    min_job_age_days = (
        settings.hire_check_min_job_age_days
        if min_job_age_days is None
        else min_job_age_days
    )
    not_hired_after_days = (
        settings.hire_not_hired_after_days
        if not_hired_after_days is None
        else not_hired_after_days
    )

    stats = HireRefreshStats()

    if not dry_run:
        stats.backfilled_local = backfill_hired_labels(
            db, not_hired_after_days=not_hired_after_days
        )
        stats.labeled_hired += stats.backfilled_local

    jobs = select_jobs_for_hire_check(
        db,
        limit=max(0, limit),
        cooldown_hours=cooldown_hours,
        min_job_age_days=min_job_age_days,
    )
    stats.candidates = len(jobs)

    if not jobs:
        return stats

    auth = UpworkAuth(db)
    token = auth.get_valid_token()
    client = UpworkClient(token)

    for index, job in enumerate(jobs, start=1):
        lookup_ids = _job_lookup_ids(job)
        if not lookup_ids:
            stats.missing += 1
            continue

        hired: int | None = None
        last_error: str | None = None
        api_ok = False
        for lookup_id in lookup_ids:
            try:
                hired = client.get_job_hire_count(lookup_id)
                api_ok = True
                if hired is not None:
                    break
            except UpworkRateLimitError as exc:
                stats.stopped_early = f"rate_limit: {exc}"
                if not dry_run:
                    db.commit()
                return stats
            except UpworkCloudflareError as exc:
                stats.stopped_early = f"cloudflare: {exc}"
                if not dry_run:
                    db.commit()
                return stats
            except UpworkAPIError as exc:
                last_error = str(exc)
                continue

        stats.checked += 1
        old = job.total_hired if job.total_hired is not None else 0
        now = datetime.utcnow()
        previous_check = job.hire_checked_at

        if hired is None:
            stats.missing += 1
            # Note down the check so this job rotates to the back next run
            if api_ok and not dry_run:
                _write_hire_fields(db, job.id, hire_checked_at=now)
                db.commit()
            print(
                f"[{index}/{stats.candidates}] job_id={job.id} — hire status unavailable"
                + (f" ({last_error[:120]})" if last_error else "")
                + f" · checked_at={now.isoformat(timespec='seconds')}"
            )
        else:
            should_update_count = hired > old or (not only_increase and hired != old)
            first_hire = old == 0 and hired > 0 and job.hire_detected_at is None

            label, label_changed = _apply_hire_label(
                total_hired=hired,
                previous_label=job.hire_label,
                age_anchor=_job_age_anchor(job),
                not_hired_after_days=not_hired_after_days,
                now=now,
            )

            if not dry_run:
                _write_hire_fields(
                    db,
                    job.id,
                    total_hired=hired if should_update_count else None,
                    hire_checked_at=now,
                    hire_detected_at=now if first_hire else None,
                    set_hire_detected=first_hire,
                    hire_label=label if label_changed else None,
                    hire_labeled_at=now if label_changed else None,
                    set_hire_label=label_changed,
                )
                db.commit()

            if hired > 0:
                if should_update_count:
                    stats.updated_hired += 1
                if label_changed and label == "hired":
                    stats.labeled_hired += 1
                print(
                    f"[{index}/{stats.candidates}] job_id={job.id} HIRED {old} → {hired} "
                    f"— {job.title[:50]} · label={label}"
                )
            else:
                stats.still_zero += 1
                if label_changed and label == "not_hired":
                    stats.labeled_not_hired += 1
                if index % 25 == 0 or index == stats.candidates:
                    prev = (
                        previous_check.isoformat(timespec="minutes")
                        if previous_check
                        else "never"
                    )
                    print(
                        f"[{index}/{stats.candidates}] still 0 hires "
                        f"· prev_check={prev} · checked_at={now.isoformat(timespec='seconds')}"
                        f" · label={label or 'pending'}"
                    )

        if index < stats.candidates and delay_seconds > 0:
            time.sleep(delay_seconds)

    return stats

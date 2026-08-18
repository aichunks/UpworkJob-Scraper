from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, func
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Job, JobKeyword, Keyword
from app.schemas import (
    ClassificationStatsResponse,
    JobClassifyRequest,
    JobListResponse,
    JobOutcomeRequest,
    JobResponse,
)
from app.services.budget_filters import apply_budget_filters
from app.services.custom_filters import (
    apply_custom_exclusions,
    list_custom_exclusion_rules,
)
from app.services.scraper import JobScraper
from app.services.safety import ScrapeCooldownError, check_scrape_cooldown, scrape_limits_summary
from app.upwork.auth import UpworkAuth, UpworkAuthError
from app.upwork.client import UpworkAPIError, UpworkCloudflareError, UpworkRateLimitError

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

SORTABLE_FIELDS = {
    "title": Job.title,
    "published_at": Job.published_at,
    "scraped_at": Job.scraped_at,
    "total_applicants": Job.total_applicants,
    "total_proposals": Job.total_proposals,
    "total_invites_sent": Job.total_invites_sent,
    "total_interviewed": Job.total_interviewed,
    "total_hired": Job.total_hired,
    "budget_amount": Job.budget_amount,
    "client_feedback_score": Job.client_feedback_score,
    "client_total_spent": Job.client_total_spent,
    "client_total_hires": Job.client_total_hires,
    "client_country": Job.client_country,
    "experience_level": Job.experience_level,
    "enterprise": Job.enterprise,
    "premium": Job.premium,
    "location_mandatory": Job.location_mandatory,
    "bid_labeled_at": Job.bid_labeled_at,
    "ml_label_at": Job.ml_label_at,
    "ml_bid_probability": Job.ml_bid_probability,
    "profile_match_score": Job.profile_match_score,
}

# Sort key that groups by publish day (newest day first) and ranks jobs inside
# each day by ML bid probability, so the best bets for today come before
# yesterday's best bets.
DAY_THEN_PROBABILITY_SORT = "day_then_ml_probability"

LABEL_FILTER_PATTERN = (
    "^(unclassified|unclassified_ml_bid|unclassified_ml_not_bid|unclassified_no_ml"
    "|human_bid|human_not_bid|human_i_bid|ml_bid|ml_not_bid|bid|not_bid)$"
)

OUTCOME_FILTER_PATTERN = "^(no_response|replied|interviewed|offer|completed)$"


def _apply_label_filter(query, label_filter: str | None):
    if not label_filter:
        return query

    if label_filter in ("unclassified",):
        return query.filter(Job.bid_label.is_(None))

    # Unclassified-scoped ML views: always require no human label, then narrow by
    # what the model predicted. Lets you work through the review queue by ML verdict
    # without verified jobs reappearing.
    if label_filter == "unclassified_ml_bid":
        return query.filter(Job.bid_label.is_(None), Job.ml_label == "bid")

    if label_filter == "unclassified_ml_not_bid":
        return query.filter(Job.bid_label.is_(None), Job.ml_label == "not_bid")

    if label_filter == "unclassified_no_ml":
        return query.filter(Job.bid_label.is_(None), Job.ml_label.is_(None))

    if label_filter in ("human_bid", "bid"):
        return query.filter(Job.bid_label == "bid")

    if label_filter in ("human_not_bid", "not_bid"):
        return query.filter(Job.bid_label == "not_bid")

    if label_filter == "human_i_bid":
        return query.filter(Job.bid_label == "i_bid")

    if label_filter == "ml_bid":
        return query.filter(Job.ml_label == "bid")

    if label_filter == "ml_not_bid":
        return query.filter(Job.ml_label == "not_bid")

    return query


def _job_to_response(job: Job) -> JobResponse:
    keywords = [link.keyword.word for link in job.keyword_links if link.keyword]
    data = JobResponse.model_validate(job)
    data.matched_keywords = keywords
    return data


@router.get("", response_model=JobListResponse)
def list_jobs(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    sort_by: str = Query("published_at"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    keyword: str | None = None,
    search: str | None = None,
    bid_label: str | None = Query(
        None,
        description=(
            "Filter: unclassified, unclassified_ml_bid, unclassified_ml_not_bid, "
            "unclassified_no_ml, human_bid, human_not_bid, ml_bid, ml_not_bid"
        ),
        pattern=LABEL_FILTER_PATTERN,
    ),
    bid_outcome: str | None = Query(
        None,
        description="Filter by post-bid outcome: no_response, replied, interviewed, offer, completed",
        pattern=OUTCOME_FILTER_PATTERN,
    ),
    custom_exclude: bool = Query(
        False,
        description="Apply custom quality exclusion rules (invite-only, budget/location filters)",
    ),
    days: int | None = Query(
        None,
        ge=1,
        description=(
            "Only include jobs published within the last N days "
            "(1 = today). Days are counted from local midnight."
        ),
    ),
    budget_filter: bool = Query(False, description="Enable hourly/fixed budget range filters"),
    hourly_min: float | None = Query(None, ge=0, description="Minimum hourly rate ($/hr)"),
    hourly_max: float | None = Query(None, ge=0, description="Maximum hourly rate ($/hr)"),
    fixed_min: float | None = Query(None, ge=0, description="Minimum fixed budget ($)"),
    fixed_max: float | None = Query(None, ge=0, description="Maximum fixed budget ($)"),
    db: Session = Depends(get_db),
):
    query = db.query(Job).options(joinedload(Job.keyword_links).joinedload(JobKeyword.keyword))

    if keyword:
        query = query.join(JobKeyword).join(Keyword).filter(Keyword.word.ilike(f"%{keyword}%"))

    if search:
        pattern = f"%{search}%"
        query = query.filter(
            (Job.title.ilike(pattern))
            | (Job.description.ilike(pattern))
            | (Job.skills.ilike(pattern))
        )

    query = _apply_label_filter(query, bid_label)

    if bid_outcome:
        query = query.filter(Job.bid_outcome == bid_outcome)

    if custom_exclude:
        query = apply_custom_exclusions(query)

    if days:
        # Start of the day N-1 days back, so days=1 means "today only"
        cutoff = datetime.now().replace(
            hour=0, minute=0, second=0, microsecond=0
        ) - timedelta(days=days - 1)
        query = query.filter(Job.published_at.isnot(None), Job.published_at >= cutoff)

    query = apply_budget_filters(
        query,
        enabled=budget_filter,
        hourly_min=hourly_min,
        hourly_max=hourly_max,
        fixed_min=fixed_min,
        fixed_max=fixed_max,
    )

    total = query.with_entities(func.count(func.distinct(Job.id))).scalar() or 0
    query = query.distinct()

    order_fn = desc if sort_order == "desc" else asc

    if sort_by == DAY_THEN_PROBABILITY_SORT:
        # Newest day first, then best ML bid probability inside that day, so the
        # strongest candidates for today rank above yesterday's strongest.
        published_day = func.date(Job.published_at)
        query = query.order_by(
            order_fn(published_day).nulls_last(),
            desc(Job.ml_bid_probability).nulls_last(),
            desc(Job.published_at).nulls_last(),
            desc(Job.id),
        )
    else:
        sort_col = SORTABLE_FIELDS.get(sort_by, Job.published_at)
        query = query.order_by(order_fn(sort_col).nulls_last(), desc(Job.id))

    jobs = query.offset((page - 1) * page_size).limit(page_size).all()

    return JobListResponse(
        total=total,
        page=page,
        page_size=page_size,
        jobs=[_job_to_response(j) for j in jobs],
    )


@router.get("/custom-filters")
def get_custom_filters():
    return {"rules": list_custom_exclusion_rules()}


@router.get("/classification/stats", response_model=ClassificationStatsResponse)
def classification_stats(db: Session = Depends(get_db)):
    total = db.query(func.count(Job.id)).scalar() or 0
    human_bid = db.query(func.count(Job.id)).filter(Job.bid_label == "bid").scalar() or 0
    human_not_bid = db.query(func.count(Job.id)).filter(Job.bid_label == "not_bid").scalar() or 0
    human_i_bid = db.query(func.count(Job.id)).filter(Job.bid_label == "i_bid").scalar() or 0
    outcomes = {
        name: db.query(func.count(Job.id)).filter(Job.bid_outcome == name).scalar() or 0
        for name in ("no_response", "replied", "interviewed", "offer", "completed")
    }
    # Only count ML labels on jobs a human has not decided yet, so a verified job
    # is not counted as both human_* and ml_*. The prediction stays on the row so
    # it can still be compared against the human verdict.
    ml_bid = (
        db.query(func.count(Job.id))
        .filter(Job.ml_label == "bid", Job.bid_label.is_(None))
        .scalar()
        or 0
    )
    ml_not_bid = (
        db.query(func.count(Job.id))
        .filter(Job.ml_label == "not_bid", Job.bid_label.is_(None))
        .scalar()
        or 0
    )
    return ClassificationStatsResponse(
        total=total,
        human_bid=human_bid,
        human_not_bid=human_not_bid,
        human_i_bid=human_i_bid,
        unclassified=max(0, total - human_bid - human_not_bid - human_i_bid),
        outcome_no_response=outcomes["no_response"],
        outcome_replied=outcomes["replied"],
        outcome_interviewed=outcomes["interviewed"],
        outcome_offer=outcomes["offer"],
        outcome_completed=outcomes["completed"],
        ml_bid=ml_bid,
        ml_not_bid=ml_not_bid,
        bid=human_bid,
        not_bid=human_not_bid,
    )


@router.patch("/{job_id}/classify", response_model=JobResponse)
def classify_job(job_id: int, payload: JobClassifyRequest, db: Session = Depends(get_db)):
    job = (
        db.query(Job)
        .options(joinedload(Job.keyword_links).joinedload(JobKeyword.keyword))
        .filter(Job.id == job_id)
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if payload.verify:
        human_label = payload.label or job.ml_label
        if human_label not in ("bid", "not_bid", "i_bid"):
            raise HTTPException(
                status_code=400,
                detail="Cannot verify: no ML label available and no human label provided",
            )
        job.bid_label = human_label
        job.bid_labeled_at = datetime.utcnow()
    elif payload.label is None:
        job.bid_label = None
        job.bid_labeled_at = None
    else:
        job.bid_label = payload.label
        job.bid_labeled_at = datetime.utcnow()

    # A proposal starts life with no reply. Seed the funnel when a job first
    # becomes i_bid, and drop the outcome if it stops being a job we bid on,
    # so an outcome can never linger on a job with no proposal behind it.
    if job.bid_label == "i_bid":
        if job.bid_outcome is None:
            job.bid_outcome = "no_response"
            job.bid_outcome_at = datetime.utcnow()
    else:
        job.bid_outcome = None
        job.bid_outcome_at = None

    db.commit()
    db.refresh(job)
    return _job_to_response(job)


@router.patch("/{job_id}/outcome", response_model=JobResponse)
def set_job_outcome(job_id: int, payload: JobOutcomeRequest, db: Session = Depends(get_db)):
    """Record what happened after bidding on a job."""
    job = (
        db.query(Job)
        .options(joinedload(Job.keyword_links).joinedload(JobKeyword.keyword))
        .filter(Job.id == job_id)
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if payload.outcome is not None and job.bid_label != "i_bid":
        raise HTTPException(
            status_code=400,
            detail="Only jobs marked 'i_bid' can have an outcome. Mark it as 'I bid' first.",
        )

    job.bid_outcome = payload.outcome
    job.bid_outcome_at = datetime.utcnow() if payload.outcome else None

    db.commit()
    db.refresh(job)
    return _job_to_response(job)


@router.get("/sort-fields")
def get_sort_fields():
    return {"fields": list(SORTABLE_FIELDS.keys())}


@router.get("/scrape/status")
def scrape_status(db: Session = Depends(get_db)):
    cooldown = check_scrape_cooldown(db)
    limits = scrape_limits_summary()
    return {**limits, **cooldown}


@router.get("/profile-match/status")
def profile_match_status(db: Session = Depends(get_db)):
    """Coverage of profile-similarity scores plus the profile's current state."""
    from app.services.profile_match import PROFILE_PATH

    total = db.query(func.count(Job.id)).scalar() or 0
    scored = (
        db.query(func.count(Job.id)).filter(Job.profile_match_score.isnot(None)).scalar() or 0
    )
    last_run = db.query(func.max(Job.profile_match_at)).scalar()

    profile_exists = PROFILE_PATH.exists()
    profile_modified = None
    if profile_exists:
        profile_modified = datetime.fromtimestamp(PROFILE_PATH.stat().st_mtime)

    return {
        "total": total,
        "scored": scored,
        "pending": total - scored,
        "last_run": last_run,
        "profile_path": PROFILE_PATH.name,
        "profile_exists": profile_exists,
        "profile_modified": profile_modified,
    }


@router.post("/profile-match/resync")
def resync_profile_match(
    only_missing: bool = Query(
        False,
        description="Score only jobs with no score yet, instead of re-scoring everything",
    ),
    db: Session = Depends(get_db),
):
    """Re-embed the profile and rescore jobs against it.

    The profile is always embedded fresh, so edits to ProfileDescription.md
    take effect on the next resync.
    """
    from app.services.profile_match import compute_profile_match

    try:
        stats = compute_profile_match(db, only_missing=only_missing)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return stats


@router.post("/ml-classify")
def trigger_ml_classify(db: Session = Depends(get_db)):
    """Run ML inference on all human-unlabeled jobs."""
    from ml.inference import run_batch_inference

    result = run_batch_inference(db)
    if result.error and result.classified == 0:
        raise HTTPException(status_code=400, detail=result.error)
    return {
        "classified": result.classified,
        "error": result.error,
        "predictions": result.predictions[:25],
    }


@router.post("/scrape")
def trigger_scrape(db: Session = Depends(get_db)):
    try:
        scraper = JobScraper(db)
        run = scraper.run()
        return {
            "message": "Scrape completed (read-only, official API)",
            "run_id": run.id,
            "jobs_found": run.jobs_found,
            "jobs_new": run.jobs_new,
            "jobs_updated": run.jobs_updated,
            "jobs_ml_classified": getattr(run, "jobs_ml_classified", 0),
            "ml_model_loaded": getattr(run, "ml_model_loaded", False),
            "ml_classify_error": getattr(run, "ml_classify_error", None),
            "ml_predictions_sample": getattr(run, "ml_predictions_sample", []),
            "jobs_profile_matched": getattr(run, "jobs_profile_matched", 0),
            "profile_match_error": getattr(run, "profile_match_error", None),
        }
    except ScrapeCooldownError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except UpworkCloudflareError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except UpworkRateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except UpworkAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except UpworkAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

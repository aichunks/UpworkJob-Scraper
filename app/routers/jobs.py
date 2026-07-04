from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, func
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Job, JobKeyword, Keyword
from app.schemas import ClassificationStatsResponse, JobClassifyRequest, JobListResponse, JobResponse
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
}


def _apply_bid_filter(query, bid_label: str | None):
    if not bid_label:
        return query
    if bid_label == "unclassified":
        return query.filter(Job.bid_label.is_(None))
    if bid_label in ("bid", "not_bid"):
        return query.filter(Job.bid_label == bid_label)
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
        description="Filter: bid, not_bid, or unclassified",
        pattern="^(bid|not_bid|unclassified)$",
    ),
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

    query = _apply_bid_filter(query, bid_label)

    total = query.with_entities(func.count(func.distinct(Job.id))).scalar() or 0
    query = query.distinct()

    sort_col = SORTABLE_FIELDS.get(sort_by, Job.published_at)
    order_fn = desc if sort_order == "desc" else asc
    query = query.order_by(order_fn(sort_col).nulls_last(), desc(Job.id))

    jobs = query.offset((page - 1) * page_size).limit(page_size).all()

    return JobListResponse(
        total=total,
        page=page,
        page_size=page_size,
        jobs=[_job_to_response(j) for j in jobs],
    )


@router.get("/classification/stats", response_model=ClassificationStatsResponse)
def classification_stats(db: Session = Depends(get_db)):
    total = db.query(func.count(Job.id)).scalar() or 0
    bid = db.query(func.count(Job.id)).filter(Job.bid_label == "bid").scalar() or 0
    not_bid = db.query(func.count(Job.id)).filter(Job.bid_label == "not_bid").scalar() or 0
    return ClassificationStatsResponse(
        total=total,
        bid=bid,
        not_bid=not_bid,
        unclassified=max(0, total - bid - not_bid),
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

    if payload.label is None:
        job.bid_label = None
        job.bid_labeled_at = None
    else:
        job.bid_label = payload.label
        job.bid_labeled_at = datetime.utcnow()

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

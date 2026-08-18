import json
import time
from datetime import datetime

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Job, JobKeyword, Keyword, ScrapeRun
from app.services.keywords import get_active_keywords
from app.services.safety import enforce_scrape_cooldown
from app.upwork.auth import UpworkAuth
from app.upwork.client import UpworkAPIError, UpworkClient, UpworkRateLimitError
from ml.inference import ScrapeInferenceRunner


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _money_raw(money: dict | None) -> tuple[float | None, str | None, str | None]:
    if not money:
        return None, None, None
    raw = money.get("rawValue")
    amount = float(raw) if raw is not None else None
    return amount, money.get("currency"), money.get("displayValue")


def _build_job_url(ciphertext: str | None) -> str | None:
    if not ciphertext:
        return None
    return f"https://www.upwork.com/jobs/{ciphertext}"


def _parse_node(node: dict) -> dict:
    amount, amount_currency, amount_display = _money_raw(node.get("amount"))
    hourly_min, _, _ = _money_raw(node.get("hourlyBudgetMin"))
    hourly_max, _, _ = _money_raw(node.get("hourlyBudgetMax"))
    weekly, _, _ = _money_raw(node.get("weeklyBudget"))

    client = node.get("client") or {}
    client_spent, spent_currency, _ = _money_raw(client.get("totalSpent"))
    location = client.get("location") or {}

    skills_list = node.get("skills") or []
    skills = ", ".join(s.get("prettyName") or s.get("name", "") for s in skills_list)

    preferred = node.get("preferredFreelancerLocation") or []
    preferred_str = ", ".join(preferred) if preferred else None

    job_nested = node.get("job") or {}
    attachments_raw = job_nested.get("attachments") or []
    attachments = json.dumps(
        [{"id": a.get("id"), "fileName": a.get("fileName"), "fileSize": a.get("fileSize")} for a in attachments_raw]
    ) if attachments_raw else None

    activity = (job_nested.get("activityStat") or {}).get("jobActivity") or {}

    hourly_type = node.get("hourlyBudgetType")
    job_type = "HOURLY" if hourly_type else ("FIXED" if amount is not None else None)

    return {
        "upwork_id": str(node.get("id", "")),
        "ciphertext": node.get("ciphertext"),
        "title": node.get("title", "Untitled"),
        "description": node.get("description"),
        "job_url": _build_job_url(node.get("ciphertext")),
        "budget_amount": amount,
        "budget_currency": amount_currency,
        "budget_display": amount_display,
        "hourly_budget_min": hourly_min,
        "hourly_budget_max": hourly_max,
        "weekly_budget": weekly,
        "job_type": job_type,
        "experience_level": node.get("experienceLevel"),
        "duration": node.get("durationLabel") or node.get("duration"),
        "engagement": node.get("engagement"),
        "category": node.get("category"),
        "subcategory": node.get("subcategory"),
        "skills": skills or None,
        "total_applicants": node.get("totalApplicants"),
        "total_proposals": node.get("totalApplicants"),
        "total_invites_sent": activity.get("invitesSent"),
        "total_unanswered_invites": activity.get("totalUnansweredInvites"),
        "total_interviewed": activity.get("totalInvitedToInterview"),
        "total_hired": activity.get("totalHired"),
        "total_shortlisted": None,
        "total_messaged": None,
        "preferred_locations": preferred_str,
        "location_mandatory": node.get("preferredFreelancerLocationMandatory"),
        "client_country": location.get("country"),
        "client_city": location.get("city"),
        "client_timezone": location.get("timezone"),
        "client_total_hires": client.get("totalHires"),
        "client_total_jobs": client.get("totalPostedJobs"),
        "client_total_spent": client_spent,
        "client_spent_currency": spent_currency,
        "client_total_reviews": client.get("totalReviews"),
        "client_feedback_score": client.get("totalFeedback"),
        "client_verification": client.get("verificationStatus"),
        "client_member_since": _parse_datetime(client.get("memberSinceDateTime")),
        "client_company_org_uid": None,
        "attachments": attachments,
        "enterprise": node.get("enterprise"),
        "premium": node.get("premium"),
        "published_at": _parse_datetime(node.get("publishedDateTime")),
        "created_at_upwork": _parse_datetime(node.get("createdDateTime")),
    }


def _upsert_job(db: Session, parsed: dict, keyword: Keyword) -> tuple[Job, bool, bool]:
    existing = db.query(Job).filter(Job.upwork_id == parsed["upwork_id"]).first()
    is_new = existing is None
    was_updated = False

    if existing:
        # Preserve the exact snapshot you classified against. Only refresh
        # jobs that have not been labeled yet.
        if existing.bid_label is None:
            for key, value in parsed.items():
                setattr(existing, key, value)
            existing.scraped_at = datetime.utcnow()
            was_updated = True
        job = existing
    else:
        job = Job(**parsed)
        db.add(job)
        db.flush()

    link = (
        db.query(JobKeyword)
        .filter(JobKeyword.job_id == job.id, JobKeyword.keyword_id == keyword.id)
        .first()
    )
    if not link:
        db.add(JobKeyword(job_id=job.id, keyword_id=keyword.id))

    return job, is_new, was_updated


class JobScraper:
    def __init__(self, db: Session):
        self.db = db
        self.settings = get_settings()
        auth = UpworkAuth(db)
        token = auth.get_valid_token()
        self.client = UpworkClient(token)

    def _pause(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)

    def run(self) -> ScrapeRun:
        enforce_scrape_cooldown(self.db, self.settings)

        run = ScrapeRun(status="running")
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        keywords = get_active_keywords(self.db)
        total_found = 0
        total_new = 0
        total_updated = 0
        total_ml_classified = 0
        ml_classify_error: str | None = None
        ml_predictions: list[dict] = []

        inference = ScrapeInferenceRunner()
        if not inference.ready:
            ml_classify_error = inference.error

        def classify_scraped_jobs(job_ids: list[int]) -> None:
            nonlocal total_ml_classified, ml_classify_error, ml_predictions
            result = inference.infer_job_ids(self.db, job_ids)
            total_ml_classified += result.classified
            if result.error:
                ml_classify_error = result.error
            if result.predictions:
                ml_predictions.extend(result.predictions)

        try:
            for index, keyword in enumerate(keywords):
                if index > 0:
                    self._pause(self.settings.keyword_delay_seconds)

                after = "0"
                for page_num in range(self.settings.max_pages_per_keyword):
                    if page_num > 0:
                        self._pause(self.settings.request_delay_seconds)

                    page_ml_ids: list[int] = []
                    data = self.client.search_jobs(keyword.word, after=after)
                    search = data.get("marketplaceJobPostingsSearch") or {}
                    edges = search.get("edges") or []

                    for edge in edges:
                        node = edge.get("node")
                        if not node:
                            continue
                        parsed = _parse_node(node)
                        if not parsed["upwork_id"]:
                            continue
                        job, is_new, was_updated = _upsert_job(self.db, parsed, keyword)
                        total_found += 1
                        if is_new:
                            total_new += 1
                        elif was_updated:
                            total_updated += 1
                        if job.bid_label is None:
                            page_ml_ids.append(job.id)

                    self.db.commit()
                    classify_scraped_jobs(page_ml_ids)

                    page_info = search.get("pageInfo") or {}
                    if not page_info.get("hasNextPage"):
                        break
                    after = page_info.get("endCursor") or str(int(after) + len(edges))

            run.status = "completed"
            run.keywords_searched = len(keywords)
            run.jobs_found = total_found
            run.jobs_new = total_new
            run.jobs_updated = total_updated
            run.finished_at = datetime.utcnow()
            self.db.commit()

            setattr(run, "jobs_ml_classified", total_ml_classified)
            setattr(run, "ml_classify_error", ml_classify_error)
            setattr(run, "ml_model_loaded", inference.ready)
            setattr(run, "ml_predictions_sample", ml_predictions[:10])

            # Score only the newly scraped jobs against the profile; a full
            # rescore stays a manual action via the Resync profile button.
            try:
                from app.services.profile_match import compute_profile_match

                match_stats = compute_profile_match(self.db, only_missing=True)
                setattr(run, "jobs_profile_matched", match_stats.get("updated", 0))
            except Exception as exc:  # profile scoring must never fail a scrape
                setattr(run, "profile_match_error", str(exc))
        except UpworkRateLimitError as exc:
            run.status = "failed"
            run.error_message = str(exc)
            run.finished_at = datetime.utcnow()
            self.db.commit()
            raise
        except Exception as exc:
            run.status = "failed"
            run.error_message = str(exc)
            run.finished_at = datetime.utcnow()
            self.db.commit()
            raise

        run.finished_at = datetime.utcnow()
        self.db.commit()
        self.db.refresh(run)
        return run

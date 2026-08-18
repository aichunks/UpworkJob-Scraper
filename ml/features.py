"""Feature extraction for bid / not_bid classification."""

from __future__ import annotations

import json
from typing import Any

from app.models import Job

NUMERIC_FIELDS = [
    "budget_amount",
    "hourly_budget_min",
    "hourly_budget_max",
    "weekly_budget",
    "total_applicants",
    "total_invites_sent",
    "total_interviewed",
    "total_hired",
    "client_total_hires",
    "client_total_jobs",
    "client_total_spent",
    "client_total_reviews",
    "client_feedback_score",
]

CATEGORICAL_FIELDS = [
    "job_type",
    "experience_level",
    "duration",
    "engagement",
    "category",
    "subcategory",
    "client_country",
    "client_verification",
]

BOOLEAN_FIELDS = [
    "location_mandatory",
    "enterprise",
    "premium",
]


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _skill_count(skills: str | None) -> int:
    if not skills:
        return 0
    return len([s for s in skills.split(",") if s.strip()])


def _has_attachments(raw: str | None) -> int:
    if not raw:
        return 0
    try:
        items = json.loads(raw)
        return 1 if items else 0
    except (TypeError, ValueError, json.JSONDecodeError):
        return 0


def job_to_record(job: Job | dict[str, Any]) -> dict[str, Any]:
    """Convert a Job ORM row or dict into a flat feature record."""
    if isinstance(job, dict):
        get = job.get
    else:
        get = lambda key, default=None: getattr(job, key, default)

    invites = _safe_int(get("total_invites_sent"))
    interviewed = _safe_int(get("total_interviewed"))
    raw_unanswered = get("total_unanswered_invites")
    if raw_unanswered is None:
        unanswered_invites = max(0, invites - interviewed)
    else:
        unanswered_invites = max(0, _safe_int(raw_unanswered))

    title = get("title") or ""
    description = get("description") or ""
    skills = get("skills") or ""
    text = " ".join(part for part in (title, description, skills) if part).strip()

    record: dict[str, Any] = {
        "job_id": get("id"),
        "text": text,
        "unanswered_invites": unanswered_invites,
        "skill_count": _skill_count(skills),
        "has_attachments": _has_attachments(get("attachments")),
        "has_preferred_location": 1 if get("preferred_locations") else 0,
        "job_type_hourly": 1 if get("job_type") == "HOURLY" else 0,
    }

    for field in NUMERIC_FIELDS:
        record[field] = _safe_float(get(field))

    for field in BOOLEAN_FIELDS:
        value = get(field)
        record[field] = 1 if value else 0

    for field in CATEGORICAL_FIELDS:
        value = get(field)
        record[field] = str(value) if value not in (None, "") else "unknown"

    return record

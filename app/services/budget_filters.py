"""Optional min/max budget filters for hourly and fixed jobs."""

from __future__ import annotations

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Query

from app.models import Job


def _hourly_job_condition():
    return or_(
        Job.job_type == "HOURLY",
        Job.hourly_budget_min.isnot(None),
        Job.hourly_budget_max.isnot(None),
    )


def _fixed_job_condition():
    return and_(
        Job.budget_amount.isnot(None),
        or_(Job.job_type == "FIXED", Job.job_type.is_(None), Job.job_type != "HOURLY"),
    )


def _hourly_range_condition(hourly_min: float | None, hourly_max: float | None):
    job_min = func.coalesce(Job.hourly_budget_min, Job.hourly_budget_max)
    job_max = func.coalesce(Job.hourly_budget_max, Job.hourly_budget_min)
    clauses = [_hourly_job_condition(), job_min.isnot(None), job_max.isnot(None)]
    if hourly_min is not None:
        clauses.append(job_max >= hourly_min)
    if hourly_max is not None:
        clauses.append(job_min <= hourly_max)
    return and_(*clauses)


def _fixed_range_condition(fixed_min: float | None, fixed_max: float | None):
    clauses = [_fixed_job_condition()]
    if fixed_min is not None:
        clauses.append(Job.budget_amount >= fixed_min)
    if fixed_max is not None:
        clauses.append(Job.budget_amount <= fixed_max)
    return and_(*clauses)


def apply_budget_filters(
    query: Query,
    *,
    enabled: bool,
    hourly_min: float | None = None,
    hourly_max: float | None = None,
    fixed_min: float | None = None,
    fixed_max: float | None = None,
) -> Query:
    if not enabled:
        return query

    branches = []
    hourly_active = hourly_min is not None or hourly_max is not None
    fixed_active = fixed_min is not None or fixed_max is not None

    if hourly_active:
        branches.append(_hourly_range_condition(hourly_min, hourly_max))
    if fixed_active:
        branches.append(_fixed_range_condition(fixed_min, fixed_max))

    if not branches:
        return query

    return query.filter(or_(*branches))

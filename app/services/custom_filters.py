"""Custom exclusion rules for surfacing higher-quality job matches."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import and_, not_, or_
from sqlalchemy.orm import Query

from app.models import Job

# Registry: (id, label, sql_filter_builder)
# Each builder returns a SQLAlchemy condition meaning "exclude this job".
CustomRule = tuple[str, str, Callable[[], object]]

FIXED_BUDGET_MAX = 200.0
HOME_COUNTRY = "india"
LOW_BUDGET_COUNTRIES = ("india", "pakistan")
CLIENT_MIN_AGE_DAYS = 365

# Regions/countries that typically block India-based freelancers
NON_INDIA_LOCATION_MARKERS = (
    "americas",
    "north america",
    "latin america",
    "latam",
    "europe",
    "united states",
    "united kingdom",
    "u.s.",
    "u.s.a",
    "usa",
    "canada",
    "australia",
    "new zealand",
    "uk only",
    "us only",
    "u.s. only",
    "americas-only",
    "europe only",
    "eu only",
)

# Signals that the description is stating a freelancer location preference
LOCATION_PREF_SIGNALS = (
    "location:",
    "preferred location",
    "location preference",
    "preferred qualifications",
    "must be located",
    "must be based",
    "must be in us",
    "must be in the us",
    "must be in canada",
    "only freelancers from",
    "only open to",
    "candidates must be",
    "americas-only",
    "u.s. only",
    "us only",
    "uk only",
)


def _text_contains_any(column, needles: tuple[str, ...]):
    return or_(*(column.ilike(f"%{needle}%") for needle in needles))


def _preferred_field_allows_india():
    return Job.preferred_locations.ilike(f"%{HOME_COUNTRY}%")


def _invite_only_interviewing_condition():
    """Exclude jobs where interviewing appears invite-only (unanswered invites remain)."""
    return and_(
        Job.total_invites_sent.isnot(None),
        Job.total_interviewed.isnot(None),
        Job.total_invites_sent > 0,
        Job.total_interviewed > 0,
        Job.total_invites_sent > Job.total_interviewed,
    )


def _low_fixed_budget_india_pakistan_condition():
    """Exclude India/Pakistan jobs with fixed budget below threshold."""
    location_match = or_(
        *[
            clause
            for country in LOW_BUDGET_COUNTRIES
            for clause in (
                Job.client_country.ilike(f"%{country}%"),
                Job.preferred_locations.ilike(f"%{country}%"),
            )
        ]
    )
    fixed_budget = and_(
        or_(Job.job_type == "FIXED", and_(Job.job_type != "HOURLY", Job.budget_amount.isnot(None))),
        Job.budget_amount.isnot(None),
        Job.budget_amount < FIXED_BUDGET_MAX,
    )
    return and_(location_match, fixed_budget)


def preferred_location_without_india_condition():
    """Exclude jobs that restrict location and do not include India.

    Covers:
    1) API field preferred_locations (e.g. United States, Philippines, Europe)
    2) Description text (e.g. Location: Americas-only / Europe / U.S. Only)

    Applied only when Quality filters checkbox is on — leave these jobs visible
    for ML labeling when Quality is off.
    """
    from_api_field = and_(
        Job.preferred_locations.isnot(None),
        Job.preferred_locations != "",
        not_(_preferred_field_allows_india()),
    )

    description = Job.description
    from_description = and_(
        description.isnot(None),
        description != "",
        # Only treat description as a location barrier when preferred_locations is empty
        or_(Job.preferred_locations.is_(None), Job.preferred_locations == ""),
        _text_contains_any(description, LOCATION_PREF_SIGNALS),
        _text_contains_any(description, NON_INDIA_LOCATION_MARKERS),
        not_(description.ilike(f"%{HOME_COUNTRY}%")),
    )

    return or_(from_api_field, from_description)


# Alias used by older call sites / tests
_preferred_location_without_india_condition = preferred_location_without_india_condition


def _zero_hire_rate_stale_client_condition():
    """Exclude clients on Upwork 1+ year with 0 hires despite posting jobs."""
    one_year_ago = datetime.utcnow() - timedelta(days=CLIENT_MIN_AGE_DAYS)
    zero_hires = or_(Job.client_total_hires == 0, Job.client_total_hires.is_(None))
    has_posted_jobs = and_(Job.client_total_jobs.isnot(None), Job.client_total_jobs >= 1)
    profile_old_enough = and_(
        Job.client_member_since.isnot(None),
        Job.client_member_since <= one_year_ago,
    )
    stale_without_member_since = and_(
        Job.client_member_since.is_(None),
        Job.client_total_jobs.isnot(None),
        Job.client_total_jobs >= 3,
    )
    return and_(zero_hires, has_posted_jobs, or_(profile_old_enough, stale_without_member_since))


CUSTOM_EXCLUSION_RULES: list[CustomRule] = [
    (
        "invite_only_interviewing",
        "Exclude invite-only interviewing jobs",
        _invite_only_interviewing_condition,
    ),
    (
        "low_fixed_budget_india_pakistan",
        "Exclude India/Pakistan fixed-budget jobs under $200",
        _low_fixed_budget_india_pakistan_condition,
    ),
    (
        "preferred_location_without_india",
        "Exclude location prefs without India (API + description)",
        preferred_location_without_india_condition,
    ),
    (
        "zero_hire_rate_stale_client",
        "Exclude clients 1+ year old with 0% hire rate",
        _zero_hire_rate_stale_client_condition,
    ),
]


def custom_exclusion_condition():
    """OR of optional Quality-filter rules (checkbox)."""
    return or_(*(builder() for _, _, builder in CUSTOM_EXCLUSION_RULES))


def apply_custom_exclusions(query: Query) -> Query:
    """Keep only jobs that do not match optional Quality exclusion rules."""
    return query.filter(not_(custom_exclusion_condition()))


def list_custom_exclusion_rules() -> list[dict[str, str]]:
    return [{"id": rule_id, "label": label} for rule_id, label, _ in CUSTOM_EXCLUSION_RULES]

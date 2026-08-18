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

# Asian countries/regions that count as an acceptable location, alongside India.
# Matched against the preferred_locations field only.
ASIA_LOCATIONS = (
    "asia",
    "afghanistan",
    "armenia",
    "azerbaijan",
    "bahrain",
    "bangladesh",
    "bhutan",
    "brunei",
    "cambodia",
    "china",
    "cyprus",
    "georgia",
    "hong kong",
    "indonesia",
    "iran",
    "iraq",
    "israel",
    "japan",
    "jordan",
    "kazakhstan",
    "kuwait",
    "kyrgyzstan",
    "laos",
    "lebanon",
    "macao",
    "malaysia",
    "maldives",
    "mongolia",
    "myanmar",
    "nepal",
    "north korea",
    "oman",
    "pakistan",
    "palestinian territories",
    "philippines",
    "qatar",
    "saudi arabia",
    "singapore",
    "south korea",
    "sri lanka",
    "syria",
    "taiwan",
    "tajikistan",
    "thailand",
    "timor",
    "turkey",
    "turkmenistan",
    "united arab emirates",
    "uzbekistan",
    "vietnam",
    "yemen",
)


def _preferred_field_allows_india():
    return Job.preferred_locations.ilike(f"%{HOME_COUNTRY}%")


def _preferred_field_allows_asia():
    return or_(*(Job.preferred_locations.ilike(f"%{place}%") for place in ASIA_LOCATIONS))


def _invite_only_interviewing_condition():
    """Exclude jobs where every interview came from an invite.

    Condition: (invites sent - unanswered invites) >= interviewed > 0.
    The left side is the number of invites the client actually got a response
    to; when that covers all interviews, every interview came from an invite,
    so a proposal is unlikely to be read.

    When interviewed > (invites sent - unanswered invites) the client is
    interviewing people who applied by proposal, which is a good sign — those
    jobs are kept.

    Requires real unanswered-invite data. It cannot be derived from the other
    two counts: assuming unanswered = invites - interviewed would force
    (invites - unanswered) == interviewed and wrongly exclude every job.
    """
    return and_(
        Job.total_invites_sent.isnot(None),
        Job.total_unanswered_invites.isnot(None),
        Job.total_interviewed.isnot(None),
        Job.total_interviewed > 0,
        (Job.total_invites_sent - Job.total_unanswered_invites) >= Job.total_interviewed,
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
    """Exclude jobs whose stated location excludes India and the rest of Asia.

    Uses the preferred_locations field only:
    - No location set -> job passes (nothing to check).
    - Location set and includes India or any Asian country -> job passes.
    - Location set and includes neither -> excluded.

    Applied only when Quality filters checkbox is on — leave these jobs visible
    for ML labeling when Quality is off.
    """
    return and_(
        Job.preferred_locations.isnot(None),
        Job.preferred_locations != "",
        not_(_preferred_field_allows_india()),
        not_(_preferred_field_allows_asia()),
    )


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
        "Exclude location prefs without India or Asia",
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

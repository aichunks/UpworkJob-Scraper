from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class KeywordCreate(BaseModel):
    word: str = Field(min_length=1, max_length=255)


class KeywordResponse(BaseModel):
    id: int
    word: str
    active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class JobResponse(BaseModel):
    id: int
    upwork_id: str
    ciphertext: str | None
    title: str
    description: str | None
    job_url: str | None
    budget_amount: float | None
    budget_currency: str | None
    budget_display: str | None
    hourly_budget_min: float | None
    hourly_budget_max: float | None
    weekly_budget: float | None
    job_type: str | None
    experience_level: str | None
    duration: str | None
    engagement: str | None
    category: str | None
    subcategory: str | None
    skills: str | None
    total_applicants: int | None
    total_proposals: int | None
    total_invites_sent: int | None
    total_unanswered_invites: int | None = None
    total_interviewed: int | None
    profile_match_score: float | None = None
    total_hired: int | None
    hire_checked_at: datetime | None = None
    hire_detected_at: datetime | None = None
    hire_label: str | None = None
    hire_labeled_at: datetime | None = None
    total_shortlisted: int | None
    total_messaged: int | None
    preferred_locations: str | None
    location_mandatory: bool | None
    client_country: str | None
    client_city: str | None
    client_timezone: str | None
    client_total_hires: int | None
    client_total_jobs: int | None
    client_total_spent: float | None
    client_spent_currency: str | None
    client_total_reviews: int | None
    client_feedback_score: float | None
    client_verification: str | None
    client_member_since: datetime | None = None
    attachments: str | None
    enterprise: bool | None
    premium: bool | None
    published_at: datetime | None
    created_at_upwork: datetime | None
    scraped_at: datetime | None
    first_seen_at: datetime | None
    bid_label: str | None = None
    bid_labeled_at: datetime | None = None
    bid_outcome: str | None = None
    bid_outcome_at: datetime | None = None
    ml_label: str | None = None
    ml_label_at: datetime | None = None
    ml_bid_probability: float | None = None
    matched_keywords: list[str] = []

    model_config = {"from_attributes": True}


class JobListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    jobs: list[JobResponse]


class ScrapeRunResponse(BaseModel):
    id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    keywords_searched: int | None
    jobs_found: int | None
    jobs_new: int | None
    jobs_updated: int | None
    error_message: str | None

    model_config = {"from_attributes": True}


class AuthStatusResponse(BaseModel):
    authenticated: bool
    message: str
    login_url: str | None = None


class ManualTokenCreate(BaseModel):
    access_token: str = Field(min_length=10)
    refresh_token: str | None = None


class ExchangeCodeRequest(BaseModel):
    code: str = Field(min_length=5)


class JobClassifyRequest(BaseModel):
    label: Literal["bid", "not_bid", "i_bid"] | None = Field(
        default=None,
        description=(
            "Human label: not_bid = cannot bid; bid = can bid; "
            "i_bid = actually submitted a proposal; null clears the label"
        ),
    )
    verify: bool = Field(
        default=False,
        description="If true, confirm the current ML label as the human label (optionally overridden by label)",
    )


class JobOutcomeRequest(BaseModel):
    outcome: Literal[
        "no_response", "replied", "interviewed", "offer", "completed"
    ] | None = Field(
        default=None,
        description="What happened after bidding; null clears the outcome",
    )


class ClassificationStatsResponse(BaseModel):
    total: int
    human_bid: int
    human_not_bid: int
    human_i_bid: int
    unclassified: int
    ml_bid: int
    ml_not_bid: int
    # Outcome funnel across jobs marked i_bid
    outcome_no_response: int
    outcome_replied: int
    outcome_interviewed: int
    outcome_offer: int
    outcome_completed: int
    # Backward-compatible aliases
    bid: int
    not_bid: int

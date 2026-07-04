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
    total_interviewed: int | None
    total_hired: int | None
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
    attachments: str | None
    enterprise: bool | None
    premium: bool | None
    published_at: datetime | None
    created_at_upwork: datetime | None
    scraped_at: datetime | None
    first_seen_at: datetime | None
    bid_label: str | None = None
    bid_labeled_at: datetime | None = None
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
    label: Literal["bid", "not_bid"] | None = Field(
        description="bid = would apply; not_bid = skip; null clears label"
    )


class ClassificationStatsResponse(BaseModel):
    total: int
    bid: int
    not_bid: int
    unclassified: int

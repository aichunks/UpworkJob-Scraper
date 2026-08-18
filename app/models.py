from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Keyword(Base):
    __tablename__ = "keywords"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    word: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    job_links: Mapped[list["JobKeyword"]] = relationship(back_populates="keyword")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    upwork_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    ciphertext: Mapped[str | None] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    job_url: Mapped[str | None] = mapped_column(String(512))

    # Budget
    budget_amount: Mapped[float | None] = mapped_column(Float)
    budget_currency: Mapped[str | None] = mapped_column(String(8))
    budget_display: Mapped[str | None] = mapped_column(String(64))
    hourly_budget_min: Mapped[float | None] = mapped_column(Float)
    hourly_budget_max: Mapped[float | None] = mapped_column(Float)
    weekly_budget: Mapped[float | None] = mapped_column(Float)
    job_type: Mapped[str | None] = mapped_column(String(32))
    experience_level: Mapped[str | None] = mapped_column(String(32))
    duration: Mapped[str | None] = mapped_column(String(64))
    engagement: Mapped[str | None] = mapped_column(String(64))
    category: Mapped[str | None] = mapped_column(String(128))
    subcategory: Mapped[str | None] = mapped_column(String(128))
    skills: Mapped[str | None] = mapped_column(Text)

    # Proposals / activity
    total_applicants: Mapped[int | None] = mapped_column(Integer)
    total_proposals: Mapped[int | None] = mapped_column(Integer)
    total_invites_sent: Mapped[int | None] = mapped_column(Integer)
    total_unanswered_invites: Mapped[int | None] = mapped_column(Integer)
    total_interviewed: Mapped[int | None] = mapped_column(Integer)
    total_hired: Mapped[int | None] = mapped_column(Integer)
    hire_checked_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    hire_detected_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    # Outcome label for hire-likelihood training (hired / not_hired)
    hire_label: Mapped[str | None] = mapped_column(String(16), index=True)
    hire_labeled_at: Mapped[datetime | None] = mapped_column(DateTime)
    total_shortlisted: Mapped[int | None] = mapped_column(Integer)
    total_messaged: Mapped[int | None] = mapped_column(Integer)

    # Similarity between this job and the freelancer profile (0-100)
    profile_match_score: Mapped[float | None] = mapped_column(Float, index=True)
    profile_match_hash: Mapped[str | None] = mapped_column(String(32))
    profile_match_vector: Mapped[bytes | None] = mapped_column(LargeBinary)
    profile_match_at: Mapped[datetime | None] = mapped_column(DateTime)

    # Location
    preferred_locations: Mapped[str | None] = mapped_column(Text)
    location_mandatory: Mapped[bool | None] = mapped_column(Boolean)
    client_country: Mapped[str | None] = mapped_column(String(128))
    client_city: Mapped[str | None] = mapped_column(String(128))
    client_timezone: Mapped[str | None] = mapped_column(String(64))

    # Client details
    client_total_hires: Mapped[int | None] = mapped_column(Integer)
    client_total_jobs: Mapped[int | None] = mapped_column(Integer)
    client_total_spent: Mapped[float | None] = mapped_column(Float)
    client_spent_currency: Mapped[str | None] = mapped_column(String(8))
    client_total_reviews: Mapped[int | None] = mapped_column(Integer)
    client_feedback_score: Mapped[float | None] = mapped_column(Float)
    client_verification: Mapped[str | None] = mapped_column(String(32))
    client_member_since: Mapped[datetime | None] = mapped_column(DateTime)
    client_company_org_uid: Mapped[str | None] = mapped_column(String(64))

    # Attachments (JSON string of file names)
    attachments: Mapped[str | None] = mapped_column(Text)

    enterprise: Mapped[bool | None] = mapped_column(Boolean)
    premium: Mapped[bool | None] = mapped_column(Boolean)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at_upwork: Mapped[datetime | None] = mapped_column(DateTime)
    scraped_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    # Manual labels for classifier training.
    #   not_bid = cannot bid, bid = can bid, i_bid = actually submitted a proposal
    bid_label: Mapped[str | None] = mapped_column(String(16), index=True)
    bid_labeled_at: Mapped[datetime | None] = mapped_column(DateTime)

    # What happened after submitting a proposal. Only meaningful when
    # bid_label == "i_bid"; set to "no_response" the moment a job is marked i_bid.
    bid_outcome: Mapped[str | None] = mapped_column(String(24), index=True)
    bid_outcome_at: Mapped[datetime | None] = mapped_column(DateTime)

    # ML predictions (separate from human labels; refreshed on scrape)
    ml_label: Mapped[str | None] = mapped_column(String(16), index=True)
    ml_label_at: Mapped[datetime | None] = mapped_column(DateTime)
    ml_bid_probability: Mapped[float | None] = mapped_column(Float)

    keyword_links: Mapped[list["JobKeyword"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class JobKeyword(Base):
    __tablename__ = "job_keywords"
    __table_args__ = (UniqueConstraint("job_id", "keyword_id", name="uq_job_keyword"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False)
    keyword_id: Mapped[int] = mapped_column(ForeignKey("keywords.id", ondelete="CASCADE"), nullable=False)

    job: Mapped["Job"] = relationship(back_populates="keyword_links")
    keyword: Mapped["Keyword"] = relationship(back_populates="job_links")


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[str | None] = mapped_column(Text)
    token_type: Mapped[str] = mapped_column(String(32), default="Bearer")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class ScrapeRun(Base):
    __tablename__ = "scrape_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(32), default="running")
    keywords_searched: Mapped[int | None] = mapped_column(Integer)
    jobs_found: Mapped[int | None] = mapped_column(Integer)
    jobs_new: Mapped[int | None] = mapped_column(Integer)
    jobs_updated: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)

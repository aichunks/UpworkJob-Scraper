from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

settings = get_settings()

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _migrate_sqlite_columns() -> None:
    """Add new columns to existing SQLite DBs without Alembic."""
    if not settings.database_url.startswith("sqlite"):
        return

    inspector = inspect(engine)
    if "jobs" not in inspector.get_table_names():
        return

    existing = {c["name"] for c in inspector.get_columns("jobs")}
    alters = []
    if "bid_label" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN bid_label VARCHAR(16)")
    if "bid_labeled_at" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN bid_labeled_at DATETIME")
    if "ml_label" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN ml_label VARCHAR(16)")
    if "ml_label_at" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN ml_label_at DATETIME")
    if "ml_bid_probability" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN ml_bid_probability FLOAT")
    if "client_member_since" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN client_member_since DATETIME")
    if "hire_checked_at" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN hire_checked_at DATETIME")
    if "hire_detected_at" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN hire_detected_at DATETIME")
    if "hire_label" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN hire_label VARCHAR(16)")
    if "hire_labeled_at" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN hire_labeled_at DATETIME")
    if "total_unanswered_invites" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN total_unanswered_invites INTEGER")
    if "profile_match_score" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN profile_match_score FLOAT")
    if "profile_match_hash" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN profile_match_hash VARCHAR(32)")
    if "profile_match_vector" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN profile_match_vector BLOB")
    if "profile_match_at" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN profile_match_at DATETIME")
    if "bid_outcome" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN bid_outcome VARCHAR(24)")
    if "bid_outcome_at" not in existing:
        alters.append("ALTER TABLE jobs ADD COLUMN bid_outcome_at DATETIME")

    if not alters:
        # Still ensure indexes for columns that may already exist
        with engine.begin() as conn:
            _ensure_hire_indexes(conn, existing)
        return

    with engine.begin() as conn:
        for stmt in alters:
            conn.execute(text(stmt))
        if "bid_label" not in existing:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_bid_label ON jobs (bid_label)"))
        if "ml_label" not in existing:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_ml_label ON jobs (ml_label)"))
        if "hire_checked_at" not in existing:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_hire_checked_at ON jobs (hire_checked_at)"))
        if "hire_detected_at" not in existing:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_hire_detected_at ON jobs (hire_detected_at)"))
        if "hire_label" not in existing:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_hire_label ON jobs (hire_label)"))
        if "bid_outcome" not in existing:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_bid_outcome ON jobs (bid_outcome)"))
        _ensure_hire_indexes(conn, existing | {"hire_label", "hire_labeled_at"})


def _ensure_hire_indexes(conn, existing: set[str]) -> None:
    if "hire_label" in existing:
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_hire_label ON jobs (hire_label)"))


def init_db() -> None:
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _migrate_sqlite_columns()

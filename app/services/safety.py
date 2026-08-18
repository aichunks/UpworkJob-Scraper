from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import ScrapeRun


class ScrapeCooldownError(Exception):
    def __init__(self, next_allowed_at: datetime):
        self.next_allowed_at = next_allowed_at
        hours = get_settings().min_hours_between_scrapes
        super().__init__(
            f"Scrape cooldown active. Wait until {next_allowed_at.isoformat(timespec='minutes')} "
            f"(minimum {hours}h between runs to protect your Upwork account)."
        )


# A run left in "running" for longer than this is treated as dead (crash, kill,
# power loss) so a stranded row cannot block scraping forever.
STALE_RUNNING_HOURS = 2.0


def get_last_completed_scrape(db: Session) -> ScrapeRun | None:
    return (
        db.query(ScrapeRun)
        .filter(ScrapeRun.status == "completed", ScrapeRun.finished_at.isnot(None))
        .order_by(ScrapeRun.finished_at.desc())
        .first()
    )


def get_active_scrape(db: Session) -> ScrapeRun | None:
    """Most recent in-flight run, ignoring ones stale enough to be dead.

    A run only becomes "completed" at the very end, so without this an
    overlapping scrape sees no recent completed run and starts anyway.
    """
    cutoff = datetime.utcnow() - timedelta(hours=STALE_RUNNING_HOURS)
    return (
        db.query(ScrapeRun)
        .filter(ScrapeRun.status == "running", ScrapeRun.started_at >= cutoff)
        .order_by(ScrapeRun.started_at.desc())
        .first()
    )


def _utc_iso(value: datetime) -> str:
    """Stamp a naive UTC datetime with Z so browsers don't read it as local time."""
    return value.isoformat(timespec="minutes") + "Z"


def check_scrape_cooldown(db: Session, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    if not settings.safe_mode:
        return {"allowed": True, "next_allowed_at": None, "hours_remaining": 0}

    now = datetime.utcnow()

    # An in-flight scrape blocks a second one outright, regardless of cooldown.
    active = get_active_scrape(db)
    if active:
        next_allowed = active.started_at + timedelta(
            hours=settings.min_hours_between_scrapes
        )
        return {
            "allowed": False,
            "next_allowed_at": _utc_iso(next_allowed),
            "hours_remaining": round(
                max(0.0, (next_allowed - now).total_seconds() / 3600), 2
            ),
            "scrape_in_progress": True,
            "last_scrape_at": _utc_iso(active.started_at),
        }

    last = get_last_completed_scrape(db)
    if not last or not last.finished_at:
        return {"allowed": True, "next_allowed_at": None, "hours_remaining": 0}

    cooldown = timedelta(hours=settings.min_hours_between_scrapes)
    next_allowed = last.finished_at + cooldown

    if now < next_allowed:
        remaining = (next_allowed - now).total_seconds() / 3600
        return {
            "allowed": False,
            "next_allowed_at": _utc_iso(next_allowed),
            "hours_remaining": round(remaining, 2),
            "last_scrape_at": _utc_iso(last.finished_at),
        }

    return {
        "allowed": True,
        "next_allowed_at": None,
        "hours_remaining": 0,
        "last_scrape_at": _utc_iso(last.finished_at),
    }


def enforce_scrape_cooldown(db: Session, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    if not settings.safe_mode:
        return

    status = check_scrape_cooldown(db, settings)
    if not status["allowed"]:
        # Strip the Z back off so this stays naive UTC like the rest of the code
        next_at = datetime.fromisoformat(status["next_allowed_at"].rstrip("Z"))
        raise ScrapeCooldownError(next_at)


def scrape_limits_summary(settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    max_per_keyword = settings.jobs_per_page * settings.max_pages_per_keyword
    return {
        "safe_mode": settings.safe_mode,
        "read_only": True,
        "uses_official_api": True,
        "jobs_per_page": settings.jobs_per_page,
        "max_pages_per_keyword": settings.max_pages_per_keyword,
        "max_jobs_per_keyword": max_per_keyword,
        "request_delay_seconds": settings.request_delay_seconds,
        "keyword_delay_seconds": settings.keyword_delay_seconds,
        "min_hours_between_scrapes": settings.min_hours_between_scrapes,
    }

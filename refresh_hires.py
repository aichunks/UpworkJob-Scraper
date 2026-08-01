#!/usr/bin/env python3
"""Check hire status on old scraped jobs and write hire_label for training.

Safe by default: small batch, cooldown between rechecks, delay between API calls.
Always notes hire_checked_at so the next run prioritizes never/oldest-checked jobs.

Does not touch scrape cadence, bid labels, ML fields, or scraped_at.

Examples:
    python refresh_hires.py
    python refresh_hires.py --limit 20 --cooldown-hours 72
    python refresh_hires.py --backfill-only
    python refresh_hires.py --dry-run
"""

from __future__ import annotations

import argparse

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.services.hire_status import backfill_hired_labels, refresh_job_hires


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description=(
            "Label old scraped jobs by hire outcome (hired / not_hired) "
            "using a low-rate Upwork hire-status check"
        )
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help=f"Max jobs to check via API (default: {settings.hire_check_default_limit})",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        help=f"Seconds between API calls (default: {settings.hire_check_delay_seconds})",
    )
    parser.add_argument(
        "--cooldown-hours",
        type=float,
        default=None,
        help=(
            "Skip jobs checked within this many hours "
            f"(default: {settings.hire_check_cooldown_hours})"
        ),
    )
    parser.add_argument(
        "--min-job-age-days",
        type=float,
        default=None,
        help=(
            "Only check jobs at least this old "
            f"(default: {settings.hire_check_min_job_age_days})"
        ),
    )
    parser.add_argument(
        "--not-hired-after-days",
        type=float,
        default=None,
        help=(
            "Label still-zero jobs as not_hired after this many days "
            f"(default: {settings.hire_not_hired_after_days})"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Call Upwork but do not write to the database",
    )
    parser.add_argument(
        "--allow-decrease",
        action="store_true",
        help="Also write if hire count decreased (default: only when hires increase)",
    )
    parser.add_argument(
        "--backfill-only",
        action="store_true",
        help="Only label jobs that already have total_hired > 0 (zero API calls)",
    )
    # Backward-compatible alias
    parser.add_argument(
        "--skip-checked-within-hours",
        type=float,
        default=None,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args()

    cooldown = (
        args.skip_checked_within_hours
        if args.skip_checked_within_hours is not None
        else args.cooldown_hours
    )

    init_db()
    db = SessionLocal()
    try:
        if args.backfill_only:
            n = backfill_hired_labels(db, not_hired_after_days=args.not_hired_after_days)
            print(f"Backfilled hire_label=hired on {n} job(s) (no Upwork calls)")
            return

        limit = settings.hire_check_default_limit if args.limit is None else args.limit
        delay = settings.hire_check_delay_seconds if args.delay is None else args.delay
        cooldown_hours = (
            settings.hire_check_cooldown_hours if cooldown is None else cooldown
        )
        min_age = (
            settings.hire_check_min_job_age_days
            if args.min_job_age_days is None
            else args.min_job_age_days
        )

        print(
            f"Hire check: limit={limit} delay={delay}s cooldown={cooldown_hours}h "
            f"min_age={min_age}d (oldest / never-checked first)"
        )

        stats = refresh_job_hires(
            db,
            limit=limit,
            delay_seconds=delay,
            cooldown_hours=cooldown_hours,
            min_job_age_days=min_age,
            not_hired_after_days=args.not_hired_after_days,
            dry_run=args.dry_run,
            only_increase=not args.allow_decrease,
            settings=settings,
        )

        print()
        if stats.stopped_early:
            print(f"Stopped early: {stats.stopped_early}")
        print(
            f"Done. candidates={stats.candidates} checked={stats.checked} "
            f"updated_hired={stats.updated_hired} still_zero={stats.still_zero} "
            f"labeled_hired={stats.labeled_hired} labeled_not_hired={stats.labeled_not_hired} "
            f"missing={stats.missing} backfilled_local={stats.backfilled_local}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()

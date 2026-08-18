#!/usr/bin/env python3
"""Backfill total_unanswered_invites on jobs scraped before it was stored.

The invite-only quality rule needs (invites sent - unanswered invites); that
left side cannot be derived from the counts already in the DB, so the value has
to come from the Upwork API.

Safe by default: small batch, delay between API calls, stops on rate limit or
Cloudflare block. Resumable — jobs already backfilled are skipped, so run it in
chunks until nothing is pending.

Examples:
    python refresh_invites.py --dry-run
    python refresh_invites.py --limit 50
    python refresh_invites.py --limit 500 --delay 3
"""

from __future__ import annotations

import argparse
import time

from sqlalchemy import or_, text

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.models import Job
from app.upwork.auth import UpworkAuth
from app.upwork.client import (
    UpworkAPIError,
    UpworkClient,
    UpworkCloudflareError,
    UpworkRateLimitError,
)


def _lookup_ids(job: Job) -> list[str]:
    ids = []
    for value in (job.ciphertext, job.upwork_id):
        if value and value not in ids:
            ids.append(value)
    return ids


def _safe_int(value) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def select_jobs(db, limit: int) -> list[Job]:
    """Jobs still missing unanswered-invite data, most recent first.

    Only jobs that actually had invites are worth a call — with no invites the
    invite-only rule can never fire.
    """
    return (
        db.query(Job)
        .filter(Job.total_unanswered_invites.is_(None))
        .filter(Job.total_invites_sent.isnot(None), Job.total_invites_sent > 0)
        .order_by(Job.published_at.desc().nulls_last(), Job.id.desc())
        .limit(max(0, limit))
        .all()
    )


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description="Backfill unanswered-invite counts from the Upwork API"
    )
    parser.add_argument("--limit", type=int, default=40, help="Max jobs to fetch (default: 40)")
    parser.add_argument(
        "--delay",
        type=float,
        default=settings.hire_check_delay_seconds,
        help=f"Seconds between API calls (default: {settings.hire_check_delay_seconds})",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Fetch nothing; just report what is pending"
    )
    args = parser.parse_args()

    init_db()
    db = SessionLocal()
    try:
        pending = (
            db.query(Job)
            .filter(Job.total_unanswered_invites.is_(None))
            .filter(Job.total_invites_sent.isnot(None), Job.total_invites_sent > 0)
            .count()
        )
        done = db.query(Job).filter(Job.total_unanswered_invites.isnot(None)).count()
        print(f"backfilled so far: {done} · pending (jobs with invites): {pending}")

        if args.dry_run:
            jobs = select_jobs(db, args.limit)
            print(f"dry run — would fetch {len(jobs)} job(s)")
            for j in jobs[:10]:
                print(f"  job_id={j.id} invites={j.total_invites_sent} interviewed={j.total_interviewed}")
            return

        jobs = select_jobs(db, args.limit)
        if not jobs:
            print("nothing to do")
            return

        auth = UpworkAuth(db)
        client = UpworkClient(auth.get_valid_token())

        updated = missing = 0
        for index, job in enumerate(jobs, start=1):
            activity = None
            last_error = None
            for lookup_id in _lookup_ids(job):
                try:
                    activity = client.get_job_activity(lookup_id)
                    if activity:
                        break
                except (UpworkRateLimitError, UpworkCloudflareError) as exc:
                    db.commit()
                    print(f"stopped early: {exc}")
                    print(f"updated={updated} missing={missing}")
                    return
                except UpworkAPIError as exc:
                    last_error = str(exc)
                    continue

            if not activity:
                missing += 1
                print(
                    f"[{index}/{len(jobs)}] job_id={job.id} — unavailable"
                    + (f" ({last_error[:100]})" if last_error else "")
                )
            else:
                unanswered = _safe_int(activity.get("totalUnansweredInvites"))
                invites = _safe_int(activity.get("invitesSent"))
                interviewed = _safe_int(activity.get("totalInvitedToInterview"))

                sets = {"job_id": job.id}
                cols = []
                if unanswered is not None:
                    cols.append("total_unanswered_invites = :unanswered")
                    sets["unanswered"] = unanswered
                if invites is not None:
                    cols.append("total_invites_sent = :invites")
                    sets["invites"] = invites
                if interviewed is not None:
                    cols.append("total_interviewed = :interviewed")
                    sets["interviewed"] = interviewed

                if cols:
                    db.execute(
                        text(f"UPDATE jobs SET {', '.join(cols)} WHERE id = :job_id"), sets
                    )
                    db.commit()
                    updated += 1
                    answered = (invites or 0) - (unanswered or 0)
                    flag = (
                        "invite-only"
                        if interviewed and answered >= interviewed
                        else "ok"
                    )
                    print(
                        f"[{index}/{len(jobs)}] job_id={job.id} invites={invites} "
                        f"unanswered={unanswered} interviewed={interviewed} → {flag}"
                    )
                else:
                    missing += 1
                    print(f"[{index}/{len(jobs)}] job_id={job.id} — no activity counts returned")

            if index < len(jobs) and args.delay > 0:
                time.sleep(args.delay)

        print(f"\ndone · updated={updated} missing={missing} remaining={pending - updated}")
    finally:
        db.close()


if __name__ == "__main__":
    main()

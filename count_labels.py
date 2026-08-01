#!/usr/bin/env python3
"""Quick counts: bid labels and hire outcome labels."""

from sqlalchemy import func

from app.database import SessionLocal, init_db
from app.models import Job


def main() -> None:
    init_db()
    db = SessionLocal()
    try:
        total = db.query(func.count(Job.id)).scalar() or 0
        bid = db.query(func.count(Job.id)).filter(Job.bid_label == "bid").scalar() or 0
        not_bid = db.query(func.count(Job.id)).filter(Job.bid_label == "not_bid").scalar() or 0
        unclassified = max(0, total - bid - not_bid)

        hired = db.query(func.count(Job.id)).filter(Job.hire_label == "hired").scalar() or 0
        not_hired = db.query(func.count(Job.id)).filter(Job.hire_label == "not_hired").scalar() or 0
        hire_pending = db.query(func.count(Job.id)).filter(Job.hire_label.is_(None)).scalar() or 0
        hire_checked = db.query(func.count(Job.id)).filter(Job.hire_checked_at.isnot(None)).scalar() or 0

        print(f"Total:             {total}")
        print(f"Bid:               {bid}")
        print(f"Not bid:           {not_bid}")
        print(f"Unclassified:      {unclassified}")
        print()
        print(f"Hire label hired:  {hired}")
        print(f"Hire label not:    {not_hired}")
        print(f"Hire pending:      {hire_pending}")
        print(f"Hire checked once: {hire_checked}")
    finally:
        db.close()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Run ML inference on human-unlabeled jobs in the database."""

from __future__ import annotations

from app.database import SessionLocal, init_db
from ml.inference import run_batch_inference


def main() -> None:
    init_db()
    db = SessionLocal()
    try:
        result = run_batch_inference(db)
        if result.error and result.classified == 0:
            print(f"Error: {result.error}")
            return
        print(f"Classified {result.classified} job(s)")
        if result.error:
            print(f"Warning: {result.error}")
        for row in result.predictions[:20]:
            prob = row.get("ml_bid_probability")
            prob_str = f" ({prob:.0%} bid)" if prob is not None else ""
            print(f"  [{row.get('ml_label')}] job_id={row.get('job_id')}{prob_str} — {row.get('title', '')[:60]}")
    finally:
        db.close()


if __name__ == "__main__":
    main()

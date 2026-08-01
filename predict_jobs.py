#!/usr/bin/env python3
"""Score unclassified jobs with the trained bid/not_bid model."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from ml.predict import predict_unlabeled


def main() -> None:
    parser = argparse.ArgumentParser(description="Predict bid/not_bid for unlabeled jobs")
    parser.add_argument("--limit", type=int, default=50, help="Max jobs to score (default: 50)")
    parser.add_argument(
        "--min-bid-probability",
        type=float,
        default=0.5,
        help="Only show jobs predicted as bid above this probability",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="Optional CSV output path",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=Path("models/bid_classifier.joblib"),
        help="Path to trained model",
    )
    args = parser.parse_args()

    results = predict_unlabeled(limit=args.limit, model_path=args.model)
    if not results:
        print("No unlabeled jobs found.")
        return

    print(f"Scored {len(results)} unlabeled job(s)\n")
    for row in results:
        marker = "BID" if row["prediction"] == "bid" and row["bid_probability"] >= args.min_bid_probability else "skip"
        print(
            f"[{marker}] job_id={row['job_id']} "
            f"pred={row['prediction']} "
            f"bid_p={row['bid_probability']:.2f} "
            f"not_bid_p={row['not_bid_probability']:.2f}"
        )

    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with args.csv.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=["job_id", "prediction", "bid_probability", "not_bid_probability"],
            )
            writer.writeheader()
            for row in results:
                writer.writerow(
                    {
                        "job_id": row["job_id"],
                        "prediction": row["prediction"],
                        "bid_probability": f"{row['bid_probability']:.4f}",
                        "not_bid_probability": f"{row['not_bid_probability']:.4f}",
                    }
                )
        print(f"\nWrote {args.csv}")


if __name__ == "__main__":
    main()

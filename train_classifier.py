#!/usr/bin/env python3
"""Train bid / not_bid classifier from human labels in the database."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ml.text_encoder import DEFAULT_TRANSFORMER_MODEL
from ml.train import DEFAULT_META_PATH, DEFAULT_MODEL_PATH, train_classifier


def main() -> None:
    parser = argparse.ArgumentParser(description="Train bid/not_bid classifier from labeled jobs")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_MODEL_PATH,
        help=f"Where to save the model (default: {DEFAULT_MODEL_PATH})",
    )
    parser.add_argument(
        "--meta",
        type=Path,
        default=DEFAULT_META_PATH,
        help=f"Where to save training metrics (default: {DEFAULT_META_PATH})",
    )
    parser.add_argument(
        "--text-backend",
        choices=["transformer", "tfidf"],
        default="transformer",
        help="Text feature backend (default: transformer)",
    )
    parser.add_argument(
        "--transformer-model",
        default=DEFAULT_TRANSFORMER_MODEL,
        help=f"Sentence-transformers model name (default: {DEFAULT_TRANSFORMER_MODEL})",
    )
    args = parser.parse_args()

    metadata = train_classifier(
        output_path=args.output,
        meta_path=args.meta,
        text_backend=args.text_backend,
        transformer_model=args.transformer_model,
    )
    metrics = metadata["metrics"]

    print("Training complete")
    print(f"Samples:   {metadata['samples']} (bid={metadata['bid_count']}, not_bid={metadata['not_bid_count']})")
    print(f"Text:      {metadata['text_backend']}")
    if metadata.get("transformer_model"):
        print(f"Encoder:   {metadata['transformer_model']}")
    print(f"Model:     {metadata['model_path']}")
    print(f"Metrics:   {args.meta}")
    print(f"Mode:      {metrics['mode']} ({metrics['folds']} fold(s))")
    print(f"Accuracy:  {metrics['accuracy']:.3f}")
    print(f"F1 macro:  {metrics['f1_macro']:.3f}")
    print()
    print(metrics["classification_report"])
    print("Confusion matrix:")
    print(json.dumps({"labels": metrics["labels"], "matrix": metrics["confusion_matrix"]}, indent=2))


if __name__ == "__main__":
    main()

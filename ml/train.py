"""Train a bid / not_bid classifier from human labels."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack, issparse
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ml.dataset import load_labeled_jobs
from ml.features import BOOLEAN_FIELDS, CATEGORICAL_FIELDS, NUMERIC_FIELDS
from ml.text_encoder import DEFAULT_TRANSFORMER_MODEL, SentenceEmbeddingEncoder

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL_PATH = PROJECT_ROOT / "models" / "bid_classifier.joblib"
DEFAULT_META_PATH = PROJECT_ROOT / "models" / "bid_classifier_meta.json"
MIN_SAMPLES = 20
TextBackend = Literal["transformer", "tfidf"]


def _numeric_field_names() -> list[str]:
    return NUMERIC_FIELDS + [
        "unanswered_invites",
        "skill_count",
        "has_attachments",
        "has_preferred_location",
        "job_type_hourly",
    ] + BOOLEAN_FIELDS


def build_rest_preprocessor() -> ColumnTransformer:
    numeric_names = _numeric_field_names()
    return ColumnTransformer(
        transformers=[
            ("numeric", StandardScaler(), slice(0, len(numeric_names))),
            ("categorical", OneHotEncoder(handle_unknown="ignore", sparse_output=True), slice(len(numeric_names), None)),
        ],
        sparse_threshold=0.3,
    )


def build_pipeline(
    text_backend: TextBackend = "transformer",
    transformer_model: str = DEFAULT_TRANSFORMER_MODEL,
) -> Pipeline:
    numeric_names = _numeric_field_names()

    if text_backend == "tfidf":
        text_encoder = TfidfVectorizer(
            max_features=4000,
            ngram_range=(1, 2),
            min_df=2,
            stop_words="english",
        )
        sparse_threshold = 0.3
    else:
        text_encoder = SentenceEmbeddingEncoder(model_name=transformer_model)
        sparse_threshold = 0.0

    preprocessor = ColumnTransformer(
        transformers=[
            ("text", text_encoder, 0),
            ("numeric", StandardScaler(), slice(1, 1 + len(numeric_names))),
            ("categorical", OneHotEncoder(handle_unknown="ignore", sparse_output=True), slice(1 + len(numeric_names), None)),
        ],
        sparse_threshold=sparse_threshold,
    )

    classifier = LogisticRegression(
        max_iter=2000,
        class_weight="balanced",
        random_state=42,
    )

    return Pipeline(
        steps=[
            ("preprocess", preprocessor),
            ("classifier", classifier),
        ]
    )


def records_to_matrix(records: list[dict]) -> list[list]:
    numeric_names = _numeric_field_names()

    rows = []
    for record in records:
        row = [record["text"]]
        row.extend(record[name] for name in numeric_names)
        row.extend(record[name] for name in CATEGORICAL_FIELDS)
        rows.append(row)
    return rows


def matrix_without_text(x: list[list]) -> list[list]:
    return [row[1:] for row in x]


def stack_text_and_rest_features(text_features: np.ndarray, rest_features) -> csr_matrix | np.ndarray:
    text_sparse = csr_matrix(text_features)
    if issparse(rest_features):
        return hstack([text_sparse, rest_features])
    return np.hstack([text_features, np.asarray(rest_features)])


def evaluate_model(pipeline: Pipeline, x: list[list], y: list[str], folds: int = 5) -> dict:
    labels = sorted(set(y))
    fold_count = min(folds, min(y.count(label) for label in labels))
    if fold_count < 2:
        pipeline.fit(x, y)
        preds = pipeline.predict(x)
        return {
            "mode": "train_only",
            "folds": 1,
            "accuracy": float(accuracy_score(y, preds)),
            "f1_macro": float(f1_score(y, preds, average="macro", zero_division=0)),
            "classification_report": classification_report(y, preds, zero_division=0),
            "confusion_matrix": confusion_matrix(y, preds, labels=labels).tolist(),
            "labels": labels,
        }

    cv = StratifiedKFold(n_splits=fold_count, shuffle=True, random_state=42)
    preds = cross_val_predict(pipeline, x, y, cv=cv)
    return {
        "mode": "cross_validation",
        "folds": fold_count,
        "accuracy": float(accuracy_score(y, preds)),
        "f1_macro": float(f1_score(y, preds, average="macro", zero_division=0)),
        "classification_report": classification_report(y, preds, zero_division=0),
        "confusion_matrix": confusion_matrix(y, preds, labels=labels).tolist(),
        "labels": labels,
    }


def evaluate_transformer_model(x: list[list], y: list[str], transformer_model: str, folds: int = 5) -> dict:
    """Pre-encode text once, then cross-validate the classifier on stacked features."""
    labels = sorted(set(y))
    fold_count = min(folds, min(y.count(label) for label in labels))

    encoder = SentenceEmbeddingEncoder(model_name=transformer_model)
    text_features = encoder.fit(x).transform(x)
    rest_preprocessor = build_rest_preprocessor()
    rest_features = rest_preprocessor.fit_transform(matrix_without_text(x))
    features = stack_text_and_rest_features(text_features, rest_features)

    classifier = LogisticRegression(max_iter=2000, class_weight="balanced", random_state=42)

    if fold_count < 2:
        classifier.fit(features, y)
        preds = classifier.predict(features)
        mode = "train_only"
        folds_used = 1
    else:
        cv = StratifiedKFold(n_splits=fold_count, shuffle=True, random_state=42)
        preds = cross_val_predict(classifier, features, y, cv=cv)
        mode = "cross_validation"
        folds_used = fold_count

    return {
        "mode": mode,
        "folds": folds_used,
        "accuracy": float(accuracy_score(y, preds)),
        "f1_macro": float(f1_score(y, preds, average="macro", zero_division=0)),
        "classification_report": classification_report(y, preds, zero_division=0),
        "confusion_matrix": confusion_matrix(y, preds, labels=labels).tolist(),
        "labels": labels,
    }


def train_classifier(
    output_path: Path = DEFAULT_MODEL_PATH,
    meta_path: Path = DEFAULT_META_PATH,
    text_backend: TextBackend = "transformer",
    transformer_model: str = DEFAULT_TRANSFORMER_MODEL,
) -> dict:
    records, labels = load_labeled_jobs()
    if len(records) < MIN_SAMPLES:
        raise ValueError(
            f"Need at least {MIN_SAMPLES} labeled jobs (bid + not_bid). Found {len(records)}."
        )

    bid_count = labels.count("bid")
    not_bid_count = labels.count("not_bid")
    if bid_count < 5 or not_bid_count < 5:
        raise ValueError(
            f"Need at least 5 examples per class. Found bid={bid_count}, not_bid={not_bid_count}."
        )

    x = records_to_matrix(records)
    pipeline = build_pipeline(text_backend=text_backend, transformer_model=transformer_model)

    if text_backend == "transformer":
        metrics = evaluate_transformer_model(x, labels, transformer_model=transformer_model)
    else:
        metrics = evaluate_model(pipeline, x, labels)

    pipeline.fit(x, labels)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, output_path)

    metadata = {
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "samples": len(records),
        "bid_count": bid_count,
        "not_bid_count": not_bid_count,
        "model_path": str(output_path),
        "text_backend": text_backend,
        "transformer_model": transformer_model if text_backend == "transformer" else None,
        "metrics": metrics,
    }
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    return metadata


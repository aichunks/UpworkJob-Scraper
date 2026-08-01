"""Load a trained model and predict bid / not_bid."""

from __future__ import annotations

from pathlib import Path

import joblib

from ml.dataset import load_unlabeled_jobs
from ml.train import DEFAULT_MODEL_PATH, records_to_matrix

LABEL_TO_SCORE = {"not_bid": 0, "bid": 1}


def load_model(model_path: Path = DEFAULT_MODEL_PATH):
    if not model_path.exists():
        raise FileNotFoundError(
            f"Model not found at {model_path}. Train first with: python train_classifier.py"
        )
    try:
        import torch
    except ImportError:
        return joblib.load(model_path)

    if torch.cuda.is_available():
        return joblib.load(model_path)

    original_load = torch.load

    def cpu_torch_load(*args, **kwargs):
        kwargs.setdefault("map_location", torch.device("cpu"))
        return original_load(*args, **kwargs)

    torch.load = cpu_torch_load
    try:
        return joblib.load(model_path)
    finally:
        torch.load = original_load


def predict_records(
    records: list[dict],
    model_path: Path = DEFAULT_MODEL_PATH,
    model=None,
) -> list[dict]:
    if model is None:
        model = load_model(model_path)
    x = records_to_matrix(records)
    labels = model.predict(x)
    probas = model.predict_proba(x)
    classes = list(model.named_steps["classifier"].classes_)

    results = []
    for record, label, proba_row in zip(records, labels, probas):
        proba = {cls: float(score) for cls, score in zip(classes, proba_row)}
        bid_score = proba.get("bid", 0.0)
        results.append(
            {
                "job_id": record.get("job_id"),
                "prediction": label,
                "bid_probability": bid_score,
                "not_bid_probability": proba.get("not_bid", 1.0 - bid_score),
                "probabilities": proba,
            }
        )
    return results


def predict_unlabeled(limit: int | None = None, model_path: Path = DEFAULT_MODEL_PATH) -> list[dict]:
    records = load_unlabeled_jobs(limit=limit)
    return predict_records(records, model_path=model_path)

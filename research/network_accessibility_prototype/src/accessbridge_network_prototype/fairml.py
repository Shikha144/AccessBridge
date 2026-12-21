from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    brier_score_loss,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import KFold, StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.dummy import DummyClassifier, DummyRegressor

from accessbridge_network_prototype.analysis import (
    canonical_json_bytes,
    prototype_root,
    sha256_file,
)
from accessbridge_network_prototype.spatial_statistics import load_spatial_inputs


class FairMLInputError(ValueError):
    """Raised when a supervised or subgroup analysis lacks valid inputs."""


def _validated_features(
    features: Sequence[Sequence[float]] | np.ndarray,
    feature_names: Sequence[str],
) -> np.ndarray:
    matrix = np.asarray(features, dtype=float)
    if matrix.ndim != 2 or matrix.shape[0] == 0 or matrix.shape[1] == 0:
        raise FairMLInputError("Features must be a non-empty two-dimensional matrix")
    if len(feature_names) != matrix.shape[1] or len(set(feature_names)) != len(feature_names):
        raise FairMLInputError("Feature names must uniquely describe every feature column")
    if not np.isfinite(matrix).all():
        raise FairMLInputError("Features must be finite; imputation must be explicit upstream")
    return matrix


def compare_regression_models(
    features: Sequence[Sequence[float]] | np.ndarray,
    outcome: Sequence[float],
    feature_names: Sequence[str],
    folds: int = 5,
    seed: int = 20261215,
) -> dict[str, Any]:
    matrix = _validated_features(features, feature_names)
    target = np.asarray(outcome, dtype=float)
    if target.ndim != 1 or target.size != matrix.shape[0] or not np.isfinite(target).all():
        raise FairMLInputError("Regression outcome must be one finite value for each row")
    if target.size < max(10, folds * 2) or folds < 2:
        raise FairMLInputError("Regression cross-validation requires at least max(10, 2 × folds) observations")
    cv = KFold(n_splits=folds, shuffle=True, random_state=seed)
    models = {
        "mean_baseline": DummyRegressor(strategy="mean"),
        "ridge_regression": Pipeline([("scale", StandardScaler()), ("model", Ridge(alpha=1.0))]),
        "random_forest": RandomForestRegressor(
            n_estimators=300, min_samples_leaf=2, random_state=seed, n_jobs=1
        ),
    }
    results = {}
    for name, estimator in models.items():
        predictions = cross_val_predict(estimator, matrix, target, cv=cv, method="predict")
        results[name] = {
            "mae": float(mean_absolute_error(target, predictions)),
            "rmse": float(math.sqrt(mean_squared_error(target, predictions))),
            "r2": float(r2_score(target, predictions)),
            "oof_predictions": predictions.tolist(),
        }
    return {
        "task": "regression",
        "n": int(target.size),
        "features": list(feature_names),
        "folds": folds,
        "seed": seed,
        "metrics": results,
        "selection_note": "Compare held-out MAE/RMSE; select on validation data, not in-sample fit.",
    }


def compare_binary_classification_models(
    features: Sequence[Sequence[float]] | np.ndarray,
    outcome: Sequence[int],
    feature_names: Sequence[str],
    folds: int = 5,
    seed: int = 20261215,
) -> dict[str, Any]:
    matrix = _validated_features(features, feature_names)
    target = np.asarray(outcome)
    if target.ndim != 1 or target.size != matrix.shape[0] or set(np.unique(target)) != {0, 1}:
        raise FairMLInputError("Binary classification requires one 0/1 outcome per row and both classes")
    counts = np.bincount(target.astype(int), minlength=2)
    if folds < 2 or target.size < folds * 2 or counts.min() < folds:
        raise FairMLInputError("Each binary class must contain at least one observation per CV fold")
    cv = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
    models = {
        "prevalence_baseline": DummyClassifier(strategy="prior"),
        "logistic_regression": Pipeline(
            [
                ("impute", SimpleImputer(strategy="median")),
                ("scale", StandardScaler()),
                ("model", LogisticRegression(max_iter=2000, random_state=seed)),
            ]
        ),
        "random_forest": Pipeline(
            [
                ("impute", SimpleImputer(strategy="median")),
                ("model", RandomForestClassifier(
                    n_estimators=300, min_samples_leaf=2, class_weight="balanced",
                    random_state=seed, n_jobs=1,
                )),
            ]
        ),
    }
    results = {}
    for name, estimator in models.items():
        predictions = cross_val_predict(estimator, matrix, target, cv=cv, method="predict")
        probabilities = cross_val_predict(estimator, matrix, target, cv=cv, method="predict_proba")[:, 1]
        results[name] = {
            "accuracy": float(accuracy_score(target, predictions)),
            "balanced_accuracy": float(balanced_accuracy_score(target, predictions)),
            "precision": float(precision_score(target, predictions, zero_division=0)),
            "recall": float(recall_score(target, predictions, zero_division=0)),
            "f1": float(f1_score(target, predictions, zero_division=0)),
            "roc_auc": float(roc_auc_score(target, probabilities)),
            "brier_score": float(brier_score_loss(target, probabilities)),
            "oof_predictions": predictions.astype(int).tolist(),
            "oof_probabilities": probabilities.astype(float).tolist(),
        }
    return {
        "task": "binary_classification",
        "n": int(target.size),
        "class_counts": {"0": int(counts[0]), "1": int(counts[1])},
        "features": list(feature_names),
        "folds": folds,
        "seed": seed,
        "metrics": results,
        "selection_note": "Review discrimination, calibration, class balance, and intended use; accuracy alone is insufficient.",
    }


def cross_validated_permutation_importance(
    estimator,
    features: Sequence[Sequence[float]] | np.ndarray,
    outcome: Sequence[float] | Sequence[int],
    feature_names: Sequence[str],
    task: str,
    folds: int = 5,
    repeats: int = 10,
    seed: int = 20261215,
) -> list[dict[str, float | str]]:
    matrix = _validated_features(features, feature_names)
    target = np.asarray(outcome)
    if target.ndim != 1 or target.size != matrix.shape[0] or repeats < 1:
        raise FairMLInputError("Importance requires a matching one-dimensional outcome and positive repeats")
    if task == "classification":
        if set(np.unique(target)) != {0, 1} or np.bincount(target.astype(int)).min() < folds:
            raise FairMLInputError("Classification importance requires binary classes represented in each fold")
        cv = StratifiedKFold(folds, shuffle=True, random_state=seed)
        scorer = "balanced_accuracy"
    elif task == "regression":
        if matrix.shape[0] < folds * 2:
            raise FairMLInputError("Regression importance requires adequate observations per fold")
        cv = KFold(folds, shuffle=True, random_state=seed)
        scorer = "neg_mean_absolute_error"
    else:
        raise FairMLInputError("task must be classification or regression")
    importances = np.zeros((folds, matrix.shape[1]), dtype=float)
    for fold_index, (train, test) in enumerate(cv.split(matrix, target)):
        fitted = clone(estimator).fit(matrix[train], target[train])
        fold_result = permutation_importance(
            fitted,
            matrix[test],
            target[test],
            scoring=scorer,
            n_repeats=repeats,
            random_state=seed + fold_index,
            n_jobs=1,
        )
        importances[fold_index] = fold_result.importances_mean
    return [
        {
            "feature": feature_names[index],
            "mean_heldout_importance": float(importances[:, index].mean()),
            "fold_standard_deviation": float(importances[:, index].std(ddof=1)) if folds > 1 else 0.0,
        }
        for index in np.argsort(importances.mean(axis=0))[::-1]
    ]


def shap_feature_attributions(
    estimator,
    background: Sequence[Sequence[float]] | np.ndarray,
    explain: Sequence[Sequence[float]] | np.ndarray,
    feature_names: Sequence[str],
    max_background: int = 100,
) -> list[dict[str, float | str]]:
    background_matrix = _validated_features(background, feature_names)
    explain_matrix = _validated_features(explain, feature_names)
    if max_background < 1:
        raise FairMLInputError("max_background must be positive")
    import shap

    reference = background_matrix[:max_background]
    explainer = shap.Explainer(estimator, reference, feature_names=list(feature_names))
    values = np.asarray(explainer(explain_matrix).values)
    if values.ndim == 3:
        values = np.mean(np.abs(values), axis=(0, 2))
    elif values.ndim == 2:
        values = np.mean(np.abs(values), axis=0)
    else:
        raise FairMLInputError("SHAP returned an unsupported attribution shape")
    return sorted(
        [
            {"feature": feature, "mean_absolute_shap": float(value)}
            for feature, value in zip(feature_names, values)
        ],
        key=lambda item: float(item["mean_absolute_shap"]),
        reverse=True,
    )


def binary_group_fairness(
    actual: Sequence[int],
    predicted: Sequence[int],
    groups: Sequence[str],
    minimum_group_size: int = 5,
) -> dict[str, Any]:
    truth = np.asarray(actual, dtype=int)
    forecast = np.asarray(predicted, dtype=int)
    group_values = np.asarray(groups, dtype=str)
    if (
        truth.ndim != 1
        or forecast.shape != truth.shape
        or group_values.shape != truth.shape
        or set(np.unique(truth)) - {0, 1}
        or set(np.unique(forecast)) - {0, 1}
        or np.any(group_values == "")
    ):
        raise FairMLInputError("Fairness metrics require aligned binary outcomes, predictions, and non-empty group labels")
    counts = Counter(group_values.tolist())
    if len(counts) < 2:
        raise FairMLInputError("At least two explicitly supplied groups are required")
    results = {}
    for group in sorted(counts):
        mask = group_values == group
        positives = int(np.sum(truth[mask] == 1))
        negatives = int(np.sum(truth[mask] == 0))
        selection = float(np.mean(forecast[mask] == 1))
        tpr = float(np.mean(forecast[mask][truth[mask] == 1] == 1)) if positives else None
        fpr = float(np.mean(forecast[mask][truth[mask] == 0] == 1)) if negatives else None
        results[group] = {
            "n": int(mask.sum()),
            "positive_outcomes": positives,
            "negative_outcomes": negatives,
            "selection_rate": selection,
            "true_positive_rate": tpr,
            "false_positive_rate": fpr,
            "subgroup_balanced_accuracy": (
                (tpr + (1 - fpr)) / 2 if tpr is not None and fpr is not None else None
            ),
            "small_group_warning": int(mask.sum()) < minimum_group_size,
        }

    def max_difference(key: str) -> float | None:
        values = [entry[key] for entry in results.values() if entry[key] is not None]
        return max(values) - min(values) if len(values) >= 2 else None

    return {
        "subgroups": results,
        "demographic_parity_difference": max_difference("selection_rate"),
        "equal_opportunity_difference": max_difference("true_positive_rate"),
        "false_positive_rate_difference": max_difference("false_positive_rate"),
        "interpretation": (
            "Descriptive group metrics are not a fairness certification. Group definitions, sample size, "
            "label quality, error costs, and legal context must be reviewed."
        ),
    }


def reweighing_sample_weights(
    outcome: Sequence[int],
    groups: Sequence[str],
) -> np.ndarray:
    """Return Kamiran-Calders-style weights; protected groups must be explicitly supplied."""
    truth = np.asarray(outcome, dtype=int)
    group_values = np.asarray(groups, dtype=str)
    if (
        truth.ndim != 1
        or truth.shape != group_values.shape
        or set(np.unique(truth)) != {0, 1}
        or np.any(group_values == "")
        or len(set(group_values.tolist())) < 2
    ):
        raise FairMLInputError("Reweighing requires aligned binary labels and at least two supplied groups")
    n = truth.size
    label_counts = Counter(truth.tolist())
    group_counts = Counter(group_values.tolist())
    cell_counts = Counter(zip(group_values.tolist(), truth.tolist()))
    if any(count == 0 for count in cell_counts.values()):
        raise FairMLInputError("Reweighing cannot assign weights to unobserved group-outcome cells")
    weights = np.asarray(
        [
            (group_counts[group] * label_counts[label]) / (n * cell_counts[(group, label)])
            for group, label in zip(group_values, truth)
        ],
        dtype=float,
    )
    return weights


def current_data_fairml_assessment() -> dict[str, Any]:
    rows, _, source_checksums = load_spatial_inputs()
    present_attributes = sorted(
        {
            key
            for row in rows
            for key, value in row.items()
            if value is not None
        }
    )
    return {
        "status": "not_estimable_for_current_study_bundle",
        "study_observations": len(rows),
        "observation_unit": "26 assigned complete ZCTAs (ecological area-level estimates)",
        "available_outcomes": [
            "CDC PLACES modeled area-level prevalence indicators",
            "ACS area-level socioeconomic estimates",
            "Engine v3 network-distance opportunity measures",
        ],
        "protected_or_valid_subgroup_attributes_available": False,
        "reason": (
            "The validated study bundle has only 26 area-level observations, no validated individual-level labels, "
            "and no protected-class or clinically appropriate subgroup labels. Fitting or scoring a predictive/fairness "
            "model from these aggregated indicators would not support reliable deployment or subgroup conclusions."
        ),
        "methods_implemented": [
            "Dummy and regularized linear/logistic and random-forest baseline comparisons with leakage-safe cross-validation",
            "Regression MAE/RMSE/R² and binary balanced accuracy, precision, recall, F1, ROC-AUC, and Brier score",
            "Cross-validated permutation feature importance and model-agnostic SHAP attributions",
            "Subgroup selection, TPR, FPR, balanced-accuracy, demographic-parity and equal-opportunity differences",
            "Explicit group-and-label reweighing mitigation (Kamiran-Calders) when group labels are supplied",
        ],
        "data_attributes": present_attributes,
        "source_checksums": source_checksums,
        "mitigation_warning": (
            "No mitigation is applied to current AccessBridge data. Reweighing can change error tradeoffs and does not "
            "resolve biased labels, missing groups, or structural inequity."
        ),
    }


def write_fairml_assessment(output_root: Path | None = None) -> tuple[dict[str, Any], Path]:
    assessment = current_data_fairml_assessment()
    package_root = prototype_root()
    inputs = {
        **assessment["source_checksums"],
        "fairml_code_sha256": sha256_file(Path(__file__)),
        "dependency_lock_sha256": sha256_file(package_root / "uv.lock"),
    }
    run_hash = hashlib.sha256(
        canonical_json_bytes({"module_version": "1.0.0", "inputs": inputs})
    ).hexdigest()[:20]
    run_id = f"lucas-fairml-assessment-v1.0.0-{run_hash}"
    assessment.update(
        {
            "schema_version": 1,
            "module_version": "1.0.0",
            "run_id": run_id,
            "generated_utc": datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
        }
    )
    output_root = output_root or (package_root / "outputs" / "lucas_county" / "fairml")
    output_dir = Path(output_root) / run_id
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite FairML assessment {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=False)
    result_bytes = json.dumps(assessment, indent=2, allow_nan=False).encode("utf-8") + b"\n"
    result_path = output_dir / "fairml_assessment.json"
    result_path.write_bytes(result_bytes)
    report_lines = [
        "# FairML data sufficiency and method assessment",
        "",
        f"- **Run ID:** `{run_id}`",
        f"- **Observed units:** {assessment['study_observations']} area-level ZCTAs.",
        "- **Model results:** Not calculated. The current bundle has no individual-level outcome labels or valid subgroup attributes.",
        "",
        assessment["reason"],
        "",
        "## Implemented reusable methods",
        "",
        *[f"- {method}" for method in assessment["methods_implemented"]],
        "",
        assessment["mitigation_warning"],
        "",
    ]
    report_path = output_dir / "fairml_report.md"
    report_path.write_text("\n".join(report_lines), encoding="utf-8")
    (output_dir / "provenance_manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "source_checksums": inputs,
                "result_sha256": hashlib.sha256(result_bytes).hexdigest(),
                "report_sha256": sha256_file(report_path),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return assessment, output_dir

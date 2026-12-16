from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import TimeSeriesSplit

from accessbridge_network_prototype.analysis import canonical_json_bytes, prototype_root, sha256_file
from accessbridge_network_prototype.fairml import (
    FairMLInputError,
    compare_binary_classification_models,
    compare_regression_models,
    current_data_fairml_assessment,
)


class HealthPredictInputError(ValueError):
    """Raised when prediction or forecasting input data are invalid or incomplete."""


def classification_calibration(
    actual: Sequence[int],
    probabilities: Sequence[float],
    bins: int = 10,
) -> dict[str, Any]:
    truth = np.asarray(actual, dtype=int)
    forecast = np.asarray(probabilities, dtype=float)
    if (
        truth.ndim != 1
        or forecast.shape != truth.shape
        or set(np.unique(truth)) - {0, 1}
        or not np.isfinite(forecast).all()
        or (forecast < 0).any()
        or (forecast > 1).any()
        or bins < 2
    ):
        raise HealthPredictInputError("Calibration requires aligned binary labels and probabilities in [0, 1]")
    edges = np.linspace(0, 1, bins + 1)
    result_bins = []
    weighted_error = 0.0
    for index in range(bins):
        mask = (
            (forecast >= edges[index])
            & (forecast <= edges[index + 1] if index == bins - 1 else forecast < edges[index + 1])
        )
        if not mask.any():
            continue
        mean_prediction = float(forecast[mask].mean())
        observed_rate = float(truth[mask].mean())
        size = int(mask.sum())
        weighted_error += size / truth.size * abs(mean_prediction - observed_rate)
        result_bins.append(
            {
                "lower_probability": float(edges[index]),
                "upper_probability": float(edges[index + 1]),
                "n": size,
                "mean_predicted_probability": mean_prediction,
                "observed_event_rate": observed_rate,
            }
        )
    return {
        "n": int(truth.size),
        "brier_score": float(np.mean((forecast - truth) ** 2)),
        "expected_calibration_error": float(weighted_error),
        "reliability_bins": result_bins,
        "interpretation": "Calibration is estimated on the supplied held-out or out-of-fold predictions.",
    }


def compare_health_regression_models(
    features,
    outcome,
    feature_names,
    folds: int = 5,
    seed: int = 20261215,
    minimum_observations: int = 50,
) -> dict[str, Any]:
    if len(outcome) < minimum_observations:
        raise HealthPredictInputError(
            f"Health outcome modeling requires at least {minimum_observations} valid observations"
        )
    try:
        result = compare_regression_models(features, outcome, feature_names, folds=folds, seed=seed)
    except FairMLInputError as exc:
        raise HealthPredictInputError(str(exc)) from exc
    result["minimum_observation_rule"] = minimum_observations
    result["prediction_scope"] = (
        "Predictive association only; population-level performance is not evidence of individual-level risk."
    )
    return result


def compare_health_risk_models(
    features,
    outcome,
    feature_names,
    folds: int = 5,
    seed: int = 20261215,
    minimum_observations: int = 50,
) -> dict[str, Any]:
    target = np.asarray(outcome, dtype=int)
    if target.size < minimum_observations:
        raise HealthPredictInputError(
            f"Health risk modeling requires at least {minimum_observations} valid observations"
        )
    if (
        target.ndim != 1
        or set(np.unique(target)) != {0, 1}
        or np.bincount(target, minlength=2).min() < folds
    ):
        raise HealthPredictInputError("Health risk labels must contain both classes with sufficient cases per fold")
    try:
        result = compare_binary_classification_models(
            features, target, feature_names, folds=folds, seed=seed
        )
    except FairMLInputError as exc:
        raise HealthPredictInputError(str(exc)) from exc
    for model in result["metrics"].values():
        model["calibration"] = classification_calibration(
            target, model["oof_probabilities"]
        )
    result["minimum_observation_rule"] = minimum_observations
    result["prediction_scope"] = (
        "Risk estimates require external validation and decision-specific thresholds; no individual diagnosis is implied."
    )
    return result


def evaluate_univariate_forecasts(
    dates: Sequence[str],
    outcome: Sequence[float],
    frequency: str,
    splits: int = 3,
) -> dict[str, Any]:
    """Evaluate last-observation and linear-trend forecasts with expanding windows."""
    allowed_frequencies = {"month": "M", "quarter": "Q", "year": "Y"}
    if frequency not in allowed_frequencies:
        raise HealthPredictInputError("frequency must be month, quarter, or year")
    target = np.asarray(outcome, dtype=float)
    parsed_dates = pd.to_datetime(list(dates), errors="coerce")
    if (
        target.ndim != 1
        or len(dates) != target.size
        or not np.isfinite(target).all()
        or parsed_dates.isna().any()
        or target.size < max(8, splits + 4)
        or splits < 2
    ):
        raise HealthPredictInputError("Forecasting needs at least 8 valid, finite, time-indexed observations")
    periods = pd.PeriodIndex(parsed_dates, freq=allowed_frequencies[frequency])
    if periods.has_duplicates or not periods.is_monotonic_increasing:
        raise HealthPredictInputError("Forecast dates must be unique and strictly increasing")
    expected_periods = pd.period_range(periods[0], periods[-1], freq=allowed_frequencies[frequency])
    if not periods.equals(expected_periods):
        raise HealthPredictInputError("Forecast time series must have regular intervals without gaps")
    splitter = TimeSeriesSplit(n_splits=splits, test_size=1)
    predictions: dict[str, list[float]] = {"last_observation_baseline": [], "linear_trend": []}
    actual_values = []
    for train_index, test_index in splitter.split(target):
        if len(test_index) != 1:
            raise HealthPredictInputError("Forecast folds must evaluate one-step-ahead predictions")
        prediction_index = int(test_index[0])
        actual_values.append(float(target[prediction_index]))
        predictions["last_observation_baseline"].append(float(target[train_index[-1]]))
        trend = LinearRegression().fit(
            train_index.reshape(-1, 1), target[train_index]
        )
        predictions["linear_trend"].append(
            float(trend.predict(np.asarray([[prediction_index]]))[0])
        )
    observed = np.asarray(actual_values, dtype=float)
    scores = {
        name: {
            "mae": float(np.mean(np.abs(observed - np.asarray(values)))),
            "rmse": float(math.sqrt(np.mean((observed - np.asarray(values)) ** 2))),
            "rolling_origin_predictions": values,
        }
        for name, values in predictions.items()
    }
    return {
        "task": "one_step_ahead_univariate_forecast",
        "frequency": frequency,
        "observations": int(target.size),
        "evaluated_forecasts": len(actual_values),
        "forecast_periods": [str(periods[-len(actual_values) + index]) for index in range(len(actual_values))],
        "actual_values": actual_values,
        "metrics": scores,
        "validation": "Expanding-window rolling origin; each prediction uses only earlier observations.",
        "selection_note": "Compare against the last-observation baseline; limited test windows make uncertainty high.",
    }


def current_prediction_readiness() -> dict[str, Any]:
    current = current_data_fairml_assessment()
    return {
        "status": "prediction_not_supported_by_current_validated_data",
        "study_observations": current["study_observations"],
        "observation_unit": current["observation_unit"],
        "available_outcomes": current["available_outcomes"],
        "cross_sectional_only": True,
        "longitudinal_outcome_series_available": False,
        "individual_level_clinical_outcome_labels_available": False,
        "reason": (
            "Current AccessBridge inputs contain 26 cross-sectional ZCTA estimates, including model-based prevalence "
            "indicators. They do not provide longitudinal outcome observations or individual-level clinical labels. "
            "Predictive performance or individual risk would be unsupported."
        ),
        "reusable_methods": [
            "Cross-validated baseline, ridge, logistic and random-forest models with held-out metrics",
            "Out-of-fold Brier score and reliability-bin calibration summaries for binary health risks",
            "Expanding-window, one-step-ahead forecasts compared with a last-observation baseline",
            "Cross-validated permutation importance and SHAP attribution from the FairML module",
        ],
        "additional_inputs_required": [
            "A clearly defined health outcome with source, population, unit, denominator, and observation period",
            "Adequate independent observations and a leakage-safe study design",
            "For forecasting, repeated outcome measurements at a regular cadence with archived vintages",
            "For risk estimation, representative outcome labels, external/temporal validation, and calibration review",
            "For subgroup assessment, valid subgroup attributes with sufficient sample sizes and a privacy/legal review",
        ],
        "phase2_indicators_used_as_predictive_labels": False,
        "engine_v3_access_measures_used_as_health_outcomes": False,
        "source_checksums": current["source_checksums"],
    }


def write_healthpredict_readiness(output_root: Path | None = None) -> tuple[dict[str, Any], Path]:
    readiness = current_prediction_readiness()
    module_dir = prototype_root()
    inputs = {
        **readiness,
        "health_predict_code_sha256": sha256_file(Path(__file__)),
        "fairml_methods_code_sha256": sha256_file(Path(__file__).with_name("fairml.py")),
        "dependency_lock_sha256": sha256_file(module_dir / "uv.lock"),
    }
    run_hash = hashlib.sha256(
        canonical_json_bytes({"module_version": "1.0.0", "readiness": inputs})
    ).hexdigest()[:20]
    run_id = f"lucas-healthpredict-readiness-v1.0.0-{run_hash}"
    readiness.update(
        {
            "schema_version": 1,
            "module_version": "1.0.0",
            "run_id": run_id,
            "generated_utc": datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
        }
    )
    output_root = output_root or (module_dir / "outputs" / "lucas_county" / "healthpredict")
    output_dir = Path(output_root) / run_id
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite HealthPredict assessment {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=False)
    result_bytes = json.dumps(readiness, indent=2, allow_nan=False).encode("utf-8") + b"\n"
    result_path = output_dir / "healthpredict_readiness.json"
    result_path.write_bytes(result_bytes)
    report_lines = [
        "# HealthPredict data-readiness assessment",
        "",
        f"- **Run ID:** `{run_id}`",
        f"- **Current units:** {readiness['study_observations']} cross-sectional ZCTAs.",
        "- **Prediction results:** Not calculated.",
        "",
        readiness["reason"],
        "",
        "## Reusable algorithms",
        "",
        *[f"- {method}" for method in readiness["reusable_methods"]],
        "",
        "## Additional validated inputs required",
        "",
        *[f"- {requirement}" for requirement in readiness["additional_inputs_required"]],
        "",
    ]
    report_path = output_dir / "healthpredict_report.md"
    report_path.write_text("\n".join(report_lines), encoding="utf-8")
    (output_dir / "provenance_manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "source_checksums": readiness.get("source_checksums", {}),
                "result_sha256": hashlib.sha256(result_bytes).hexdigest(),
                "report_sha256": sha256_file(report_path),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return readiness, output_dir

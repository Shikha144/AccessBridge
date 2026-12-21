from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from accessbridge_network_prototype.health_predict import (
    HealthPredictInputError,
    classification_calibration,
    compare_health_regression_models,
    evaluate_univariate_forecasts,
    current_prediction_readiness,
)


def test_classification_calibration_uses_out_of_fold_probability_bins():
    result = classification_calibration([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9], bins=2)
    assert result["brier_score"] == pytest.approx(0.025)
    assert result["expected_calibration_error"] == pytest.approx(0.15)
    assert [row["n"] for row in result["reliability_bins"]] == [2, 2]


def test_forecast_validation_uses_expanding_window_and_naive_baseline():
    dates = [date.strftime("%Y-%m-%d") for date in pd.date_range("2020-01-01", periods=20, freq="MS")]
    values = np.arange(20, dtype=float)
    result = evaluate_univariate_forecasts(dates, values, frequency="month", splits=3)

    assert result["evaluated_forecasts"] == 3
    assert result["metrics"]["linear_trend"]["mae"] < result["metrics"]["last_observation_baseline"]["mae"]
    assert result["validation"].startswith("Expanding-window")


def test_health_prediction_refuses_gapped_or_insufficient_time_series():
    dates = ["2020-01-01", "2020-02-01", "2020-04-01", "2020-05-01", "2020-06-01", "2020-07-01", "2020-08-01", "2020-09-01"]
    with pytest.raises(HealthPredictInputError, match="regular intervals"):
        evaluate_univariate_forecasts(dates, range(8), frequency="month")
    with pytest.raises(HealthPredictInputError, match="at least 50"):
        compare_health_regression_models(np.ones((26, 2)), np.arange(26), ["a", "b"])


def test_current_data_readiness_does_not_claim_model_performance():
    result = current_prediction_readiness()
    assert result["study_observations"] == 26
    assert result["status"] == "prediction_not_supported_by_current_validated_data"
    assert result["longitudinal_outcome_series_available"] is False
    assert result["phase2_indicators_used_as_predictive_labels"] is False

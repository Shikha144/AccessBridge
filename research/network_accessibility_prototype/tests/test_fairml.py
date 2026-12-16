from __future__ import annotations

import numpy as np
import pytest
from sklearn.ensemble import RandomForestRegressor

from accessbridge_network_prototype.fairml import (
    FairMLInputError,
    binary_group_fairness,
    compare_binary_classification_models,
    compare_regression_models,
    cross_validated_permutation_importance,
    reweighing_sample_weights,
    shap_feature_attributions,
)


def test_cross_validated_regression_compares_baselines_without_leakage():
    x = np.arange(60, dtype=float).reshape(30, 2)
    y = 2 * x[:, 0] - x[:, 1]
    result = compare_regression_models(x, y, ["x1", "x2"], folds=5)

    assert set(result["metrics"]) == {"mean_baseline", "ridge_regression", "random_forest"}
    assert result["metrics"]["ridge_regression"]["mae"] < result["metrics"]["mean_baseline"]["mae"]
    assert len(result["metrics"]["ridge_regression"]["oof_predictions"]) == 30


def test_binary_classification_reports_discrimination_and_calibration_metrics():
    rng = np.random.default_rng(42)
    x = rng.normal(size=(80, 2))
    y = (x[:, 0] + 0.3 * x[:, 1] > 0).astype(int)
    result = compare_binary_classification_models(x, y, ["x1", "x2"], folds=4)

    assert set(result["metrics"]) == {"prevalence_baseline", "logistic_regression", "random_forest"}
    for model in result["metrics"].values():
        assert 0 <= model["balanced_accuracy"] <= 1
        assert 0 <= model["brier_score"] <= 1
        assert len(model["oof_probabilities"]) == 80


def test_cross_validated_permutation_importance_and_shap_are_computed():
    rng = np.random.default_rng(7)
    x = rng.normal(size=(40, 2))
    y = 3 * x[:, 0] + rng.normal(scale=0.1, size=40)
    importance = cross_validated_permutation_importance(
        RandomForestRegressor(n_estimators=20, random_state=4),
        x,
        y,
        ["signal", "noise"],
        task="regression",
        folds=4,
        repeats=3,
    )
    model = RandomForestRegressor(n_estimators=20, random_state=4).fit(x, y)
    shap_values = shap_feature_attributions(model, x[:20], x[20:25], ["signal", "noise"])

    assert importance[0]["feature"] == "signal"
    assert len(shap_values) == 2
    assert shap_values[0]["feature"] == "signal"
    assert shap_values[0]["mean_absolute_shap"] > shap_values[1]["mean_absolute_shap"]


def test_fairness_metrics_and_reweighing_require_explicit_groups():
    actual = [0, 1, 0, 1, 0, 1, 0, 1]
    predicted = [0, 1, 1, 1, 0, 0, 0, 1]
    groups = ["A", "A", "A", "A", "B", "B", "B", "B"]
    result = binary_group_fairness(actual, predicted, groups, minimum_group_size=5)
    weights = reweighing_sample_weights(actual, groups)

    assert result["demographic_parity_difference"] == pytest.approx(0.5)
    assert result["equal_opportunity_difference"] == pytest.approx(0.5)
    assert all(group["small_group_warning"] for group in result["subgroups"].values())
    assert np.isfinite(weights).all()
    assert len(weights) == len(actual)
    with pytest.raises(FairMLInputError, match="two explicitly supplied groups"):
        binary_group_fairness(actual, predicted, ["A"] * len(actual))


def test_fairml_rejects_small_or_invalid_model_inputs():
    with pytest.raises(FairMLInputError, match="at least max"):
        compare_regression_models([[1], [2], [3], [4]], [1, 2, 3, 4], ["x"])
    with pytest.raises(FairMLInputError, match="[Ee]ach binary class"):
        compare_binary_classification_models(
            np.ones((10, 1)), [0, 0, 0, 0, 0, 0, 0, 1, 1, 1], ["x"], folds=5
        )
    with pytest.raises(FairMLInputError, match="finite"):
        compare_regression_models([[1], [2], [np.nan], [4]], [1, 2, 3, 4], ["x"])

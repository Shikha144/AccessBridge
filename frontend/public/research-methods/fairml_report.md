# FairML data sufficiency and method assessment

- **Run ID:** `lucas-fairml-assessment-v1.0.0-5b9c6a9bc02c0d7a1b78`
- **Observed units:** 26 area-level ZCTAs.
- **Model results:** Not calculated. The current bundle has no individual-level outcome labels or valid subgroup attributes.

The validated study bundle has only 26 area-level observations, no validated individual-level labels, and no protected-class or clinically appropriate subgroup labels. Fitting or scoring a predictive/fairness model from these aggregated indicators would not support reliable deployment or subgroup conclusions.

## Implemented reusable methods

- Dummy and regularized linear/logistic and random-forest baseline comparisons with leakage-safe cross-validation
- Regression MAE/RMSE/R² and binary balanced accuracy, precision, recall, F1, ROC-AUC, and Brier score
- Cross-validated permutation feature importance and model-agnostic SHAP attributions
- Subgroup selection, TPR, FPR, balanced-accuracy, demographic-parity and equal-opportunity differences
- Explicit group-and-label reweighing mitigation (Kamiran-Calders) when group labels are supplied

No mitigation is applied to current AccessBridge data. Reweighing can change error tradeoffs and does not resolve biased labels, missing groups, or structural inequity.

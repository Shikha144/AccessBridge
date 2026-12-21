# HealthPredict data-readiness assessment

- **Run ID:** `lucas-healthpredict-readiness-v1.0.0-68d6c90e7ec2b9d048ae`
- **Current units:** 26 cross-sectional ZCTAs.
- **Prediction results:** Not calculated.

Current AccessBridge inputs contain 26 cross-sectional ZCTA estimates, including model-based prevalence indicators. They do not provide longitudinal outcome observations or individual-level clinical labels. Predictive performance or individual risk would be unsupported.

## Reusable algorithms

- Cross-validated baseline, ridge, logistic and random-forest models with held-out metrics
- Out-of-fold Brier score and reliability-bin calibration summaries for binary health risks
- Expanding-window, one-step-ahead forecasts compared with a last-observation baseline
- Cross-validated permutation importance and SHAP attribution from the FairML module

## Additional validated inputs required

- A clearly defined health outcome with source, population, unit, denominator, and observation period
- Adequate independent observations and a leakage-safe study design
- For forecasting, repeated outcome measurements at a regular cadence with archived vintages
- For risk estimation, representative outcome labels, external/temporal validation, and calibration review
- For subgroup assessment, valid subgroup attributes with sufficient sample sizes and a privacy/legal review

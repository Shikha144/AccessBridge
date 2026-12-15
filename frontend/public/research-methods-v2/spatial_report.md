# Lucas County spatial statistics and health equity

- **Run ID:** `lucas-spatial-statistics-v1.0.0-fdca137c2a6f2a8f20fc`
- **Generated UTC:** `2026-12-15T21:09:17.066220Z`
- **Study units:** 26 ZCTAs; 424,963 complete-ZCTA ACS population estimate (not county population)
- **Permutations:** 999; seed 20261215

## Global spatial autocorrelation

| Indicator | Moran's I | Permutation p |
|---|---:|---:|
| diabetes_pct | 0.6183 | 0.0010 |
| high_blood_pressure_pct | 0.5165 | 0.0010 |
| depression_pct | 0.3265 | 0.0110 |
| foodinsecu_pct | 0.7044 | 0.0010 |
| poverty_rate_pct | 0.6499 | 0.0010 |
| median_household_income_usd | 0.6283 | 0.0010 |
| no_vehicle_household_rate_pct | 0.4694 | 0.0010 |
| network_facility_opportunities_5km | 0.3426 | 0.0130 |
| network_hansen_count_potential_5km | 0.6454 | 0.0010 |

## Accessibility inequality

- Population-weighted Gini across ZCTA site-record opportunity counts within 5 km: 0.6549
- Lorenz coordinates are included in the machine-readable output.
- The Gini is area-level accessibility opportunity, not person-level realized healthcare access or provider capacity.

## Poverty-stratified area comparison

- Lowest poverty quartile: 0.000 site records per population-weighted ZCTA.
- Highest poverty quartile: 11.064.
- Difference (highest minus lowest): 11.064.
- Ecological comparison of area-level poverty and driving-network opportunity. This does not identify individual socioeconomic status or establish causal inequity.

## Area-level health-equity associations

| Indicator pair | Spearman rho | Two-sided p | n |
|---|---:|---:|---:|
| diabetes and poverty | 0.8718 | 6.69e-09 | 26 |
| diabetes and network opportunities | 0.7831 | 2.249e-06 | 26 |
| food insecurity and poverty | 0.9535 | 5.331e-14 | 26 |

## Spatial regression

Exploratory area-level association only. The cross-sectional 26-ZCTA study is small, ecological, and non-causal; estimates are not individual health risks or policy effects.

Coefficients for standardized predictors are ecological differences in diabetes prevalence percentage points per one standard deviation of the predictor. These models are presented side by side, not selected as a causal or policy model.

| Model | Term | Estimate | Standard error | Nominal p | R² / pseudo-R² | n |
|---|---|---:|---:|---:|---:|---:|
| ols | CONSTANT | 14.4500 | 0.2731 | Not reported | 0.8890 | 26 |
| ols | poverty_rate_pct (1 SD) | 3.1461 | 0.5426 | Not reported | 0.8890 | 26 |
| ols | facility_opportunities_5km (1 SD) | 0.6338 | 0.5426 | Not reported | 0.8890 | 26 |
| spatial_lag | CONSTANT | 11.2565 | 1.9826 | 1.366e-08 | 0.8995 | 26 |
| spatial_lag | poverty_rate_pct (1 SD) | 2.4871 | 0.6451 | 0.0001155 | 0.8995 | 26 |
| spatial_lag | facility_opportunities_5km (1 SD) | 0.7726 | 0.4985 | 0.1212 | 0.8995 | 26 |
| spatial_lag | W_diabetes_pct | 0.2206 | 0.1345 | 0.1009 | 0.8995 | 26 |
| spatial_error | CONSTANT | 14.4483 | 0.2516 | 0 | 0.8890 | 26 |
| spatial_error | poverty_rate_pct (1 SD) | 3.1422 | 0.5083 | 6.338e-10 | 0.8890 | 26 |
| spatial_error | facility_opportunities_5km (1 SD) | 0.6443 | 0.5115 | 0.2078 | 0.8890 | 26 |
| spatial_error | lambda | -0.0208 | 0.2496 | 0.9337 | 0.8890 | 26 |

OLS residual Moran's I: -0.0085.
Spatial-model p-values are nominal and sensitive to the small sample, model assumptions, and Queen-contiguity weights; they are not corrected for the many indicators and specifications examined.

## Limitations

- 26 assigned ZCTAs are the analytical units; area-level associations cannot be interpreted as individual-level effects.
- CDC PLACES estimates are modeled area-level prevalence, not individual diagnoses or observed service use.
- Engine v3 accessibility is facility-record count and complete-ZCTA population weighting, not provider capacity or realized access.
- The local study polygons are the existing approved research geometry; some differ from official Census boundaries.
- Local Moran and Gi* p-values are unadjusted for multiple comparisons and should not be used as confirmatory findings.
- Queen contiguity is a sensitivity-dependent spatial-weights choice; findings may change under alternate weights.

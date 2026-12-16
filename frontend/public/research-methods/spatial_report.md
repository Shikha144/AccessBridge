# Lucas County spatial statistics and health equity

- **Run ID:** `lucas-spatial-statistics-v1.0.0-78f5dcd4cafd0e89e03b`
- **Generated UTC:** `2026-12-15T19:53:46.693303Z`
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

## Spatial regression

Exploratory area-level association only. The cross-sectional 26-ZCTA study is small, ecological, and non-causal; estimates are not individual health risks or policy effects.

## Limitations

- 26 assigned ZCTAs are the analytical units; area-level associations cannot be interpreted as individual-level effects.
- CDC PLACES estimates are modeled area-level prevalence, not individual diagnoses or observed service use.
- Engine v3 accessibility is facility-record count and complete-ZCTA population weighting, not provider capacity or realized access.
- The local study polygons are the existing approved research geometry; some differ from official Census boundaries.
- Local Moran and Gi* p-values are unadjusted for multiple comparisons and should not be used as confirmatory findings.
- Queen contiguity is a sensitivity-dependent spatial-weights choice; findings may change under alternate weights.

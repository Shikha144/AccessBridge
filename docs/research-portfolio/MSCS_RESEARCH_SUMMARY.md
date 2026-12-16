# AccessBridge: MSCS research portfolio summary

## Research problem

AccessBridge investigates how area-level health and socioeconomic indicators vary across the 26 Census ZIP Code Tabulation Areas assigned to Lucas County, Ohio, and how the number and geographic distribution of HRSA-listed site records differ between those areas. The project is an exploratory computational research platform, not an official ranking or validated measure of healthcare access.

## System and computational contributions

The system combines a React/TypeScript map application with an offline Python research package. The frontend presents preserved Phase 2 indicators and optional, precomputed network and spatial research outputs. Python pipelines validate local inputs, run graph and spatial analyses, and write versioned machine-readable results, human-readable reports, and provenance manifests. This design keeps the browser from recomputing analytical results and separates new research vintages from the frozen source snapshot.

Implemented computational methods include:

- Haversine geographic distance and comparison to directed road-network shortest-path distance.
- Projected graph snapping with explicit origin and facility connectors, failed-snap reporting, and unreachable-route handling.
- ACS population-weighted summaries and Engine v3 count-based network opportunities and exponential-decay potential.
- Queen-contiguity spatial weights; Global Moran's I, Local Moran's I (LISA), and Getis-Ord Gi*.
- Population-weighted Lorenz curves and Gini summaries for area-level opportunity counts.
- Exploratory OLS, spatial lag, and spatial error models.
- Reusable cross-validation, explainability, subgroup-metric, fairness-mitigation, and forecasting utilities, gated on valid data.

## Data and reproducibility

The original Phase 2 source snapshot is `20261111T233311Z`. Network research uses separately documented December 15, 2026 HRSA prototype data, 2019–2023 ACS population estimates, and a checksummed archived OSM drive graph. The graph's original raw OSM extract is not archived. The unit of analysis is a complete ZCTA; 424,963 is the combined estimate across 26 complete ZCTAs, not Lucas County's population. Run manifests record source identities and checksums.

## Verified outputs

Previously recorded validation includes 25 Engine v2 focused tests, 43 Python research tests, 142 frontend tests, passing TypeScript checks and production build, and browser checks with zero recorded console errors or failed requests. In the December 16, 2026 consolidated validation, 12 targeted Engine v2/spatial tests passed. No full suite was rerun.

A consolidated independent check verified all-26-row Engine v2 connector arithmetic and weighted means; network, connector-inclusive, and straight-line weighted summaries matched their saved JSON values. A manual 2x2 Queen-weight calculation also matched PySAL's Moran implementation, and NumPy independently reproduced the OLS coefficients, R², and residual Moran's I from the spatial run.

The spatial run `lucas-spatial-statistics-v1.0.0-fdca137c2a6f2a8f20fc` contains 26 ZCTAs, 999 permutations, and seed `20261215`. Its report records exploratory global spatial autocorrelation estimates, an area-level 5 km opportunity Gini of 0.6549, and a poverty-quartile comparison. For example, the report lists Global Moran's I of 0.6183 for modeled diabetes prevalence and 0.6499 for poverty rate. These are outputs of the specified exploratory model, not causal findings; local spatial p-values are unadjusted.

FairML run `lucas-fairml-assessment-v1.0.0-5b9c6a9bc02c0d7a1b78` correctly reports no empirical model or fairness results because the available 26 areas do not provide suitable outcome labels or subgroup attributes. HealthPredict run `lucas-healthpredict-readiness-v1.0.0-68d6c90e7ec2b9d048ae` correctly reports prediction is unsupported because validated longitudinal outcomes and individual-level clinical labels are absent. No predictive performance is claimed.

## Limitations and future directions

Network distances are not travel times; connectors are straight-line approximations. Facility records are not provider capacity, appointments, or realized care. ACS population weights describe complete ZCTAs, not individuals or county-clipped populations. The spatial analyses are small-sample ecological and non-causal. The raw OSM extract is unavailable, local spatial p-values are not multiplicity-corrected, alternative spatial-weights sensitivity has not been implemented, and spatial-regression diagnostics are incomplete. FairML and HealthPredict methods are reusable but not empirically validated on the current data.

Potential future computer-science research includes uncertainty-aware routing under source-network variation, reproducible graph provenance, spatial-weight robustness and multiple-testing strategies, privacy-preserving subgroup evaluation, and validated spatiotemporal forecasting when suitable longitudinal data become available. Any such work requires defensible inputs and should not be inferred from the current readiness modules.

## Further technical documentation

- [Technical architecture](./TECHNICAL_ARCHITECTURE.md)
- [Algorithms and methods](./ALGORITHMS_AND_METHODS.md)
- [Validation and reproducibility](./VALIDATION_AND_REPRODUCIBILITY.md)
- Existing project methodology: [../methodology.md](../methodology.md)
- Existing project validation: [../validation.md](../validation.md)

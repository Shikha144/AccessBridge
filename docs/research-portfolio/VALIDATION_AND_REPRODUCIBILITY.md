# Validation and reproducibility

## Existing validation evidence

The following results were recorded in the preceding end-to-end verification and are reused here; no tests or builds were rerun for this documentation-only task:

| Area | Recorded result |
|---|---|
| Engine v2 focused suite | 25 tests passed |
| Python research suite | 43 tests passed |
| Frontend unit suite | 142 tests passed |
| TypeScript check | Passed |
| Production build | Passed |
| Production-browser checks | Navigation, research views, desktop/mobile layout; zero console errors and failed requests recorded |

These are previously recorded results, not the tests rerun for this consolidated validation. On December 16, 2026, a focused targeted run of the Engine v2 and spatial-statistics test modules added 12 passing tests. This run also produced two dependency warnings: a `ComplexWarning` and deprecation/runtime warnings from `spreg`/pandas, with no test failure. The test files include [`tests/test_engine_v2.py`](../../research/network_accessibility_prototype/tests/test_engine_v2.py) and [`tests/test_spatial_statistics.py`](../../research/network_accessibility_prototype/tests/test_spatial_statistics.py).

### Independent verification table

| Method | Verification performed | Evidence and result | Remaining limitation |
|---|---|---|---|
| Engine v2 shortest paths and snapping | Synthetic directed graph tests; independent component arithmetic check on all 26 Engine v2 rows | Existing one-way, snap, and disconnected-component tests passed. Connector sums matched origin+facility connector for all 26 rows, and network-inclusive distance matched path+connectors exactly within floating-point tolerance. | No independent field audit verifies every real road route or that connectors correspond to traversable roads. |
| Engine v2 weighted distances | Recomputed weighted means directly from all 26 origin populations | Network path mean: 4812.5582 m; connector-inclusive mean: 4982.0843 m; selected-facility straight-line mean: 3915.1813 m. Values matched the JSON summary. | The weights are complete-ZCTA ACS estimates, not county-clipped or individual observations. |
| Queen weights and row standardization | Manual 2x2 grid calculation plus PySAL comparison | Manual and PySAL Moran's I matched exactly at `-0.3333333333333333`; every row sum was 1.0. | Only a hand-checkable fixture, not a sensitivity comparison across alternative weights. |
| Global Moran's I | Manual formula for a four-area fixture compared with `esda.Moran` | Independently computed and library values agreed within floating-point precision. | Permutation significance for the 26-area run remains dependent on permutation settings and spatial weights. |
| Local Moran and Gi* interpretation | Implementation inspection and spatial report/test inspection | Local/colocation quadrants and 0.05 labels are reported consistently; Getis-Ord includes self and uses binary weights. | **Not multiple-testing-corrected.** No false-discovery or family-wise correction is implemented. |
| Weighted Gini and Lorenz | Direct function checks plus hand-checkable calculations | `[0,10]` with equal weights gives Gini `0.5`; `[1,3,5]` with `[1,2,3]` gives `0.212121...`; all-zero access gives `None` and a zero opportunity-share Lorenz curve; single value gives Gini `0.0`. | It measures area-level facility-record opportunity, not realized access or capacity. |
| OLS, lag, and error regression | Independent NumPy OLS coefficients and residual Moran calculation compared with the saved spatial run | Numpy and reported OLS coefficients matched; R² `0.8890345989765307` matched; residual Moran's I matched at approximately `-0.0085085264875`. Lag/error coefficients and pseudo-R² fields were inspected. | Ecological, 26-observation, exploratory and non-causal; diagnostics and robustness remain limited. Spatial lag/error convergence and assumptions require additional model-level validation. |
| Artifact path | Traced component, preparation script, public directories, and tests | `/research-methods-v2/` is intentional. The preparation script defaults to `frontend/public/research-methods-v2/`, and the active component/tests use that directory. The older `frontend/public/research-methods/` directory is empty and not referenced. | No application behavior change was required.

## Data provenance and run identities

### Frozen Phase 2 source snapshot

- Snapshot ID: `20261111T233311Z`.
- It remains separate from the later network prototype input vintage.
- Existing project methodology and validation references: [`docs/methodology.md`](../methodology.md), [`docs/validation.md`](../validation.md).

### Network engines

- Engine v2: `lucas-engine-v2.0.0-e02baa2c0932b3123236`.
- Engine v3: `lucas-engine-v3.0.0-8442eab708d441ebbc11`.
- Study area: 26 selected Lucas County ZCTAs; reported 424,963 complete-ZCTA population estimate is not Lucas County's population.
- HRSA prototype source: December 15, 2026; it is distinct from the November 11 snapshot source.
- ACS: 2019–2023 five-year estimates, including B01003 population estimates and margins of error.
- Archived graph: `lucas-county-osm-drive-20261215`, OSM drive graph in EPSG:26917. The raw OSM extract was not archived.
- Inputs, settings, code/dependency identity, run IDs, and output checksums are recorded in the run-specific provenance manifests.

### Spatial statistics and readiness assessments

- Spatial statistics: `lucas-spatial-statistics-v1.0.0-fdca137c2a6f2a8f20fc`.
- FairML readiness: `lucas-fairml-assessment-v1.0.0-5b9c6a9bc02c0d7a1b78`.
- HealthPredict readiness: `lucas-healthpredict-readiness-v1.0.0-68d6c90e7ec2b9d048ae`.
- Spatial inputs are the published Phase 2 polygons/indicators and the checksum-verified Engine v3 `all_classes` results. The spatial manifest records source and code checksums.
- FairML and HealthPredict outputs are data-readiness reports, not empirical model results. The available 26 area-level observations do not support validated individual-level labels or subgroup performance claims; there is no suitable longitudinal outcome series for forecasting.

## Reproduction instructions

Run commands from the repository root. The research package requires Python 3.12 and records its dependency resolution in `research/network_accessibility_prototype/uv.lock`.

```powershell
uv sync --project research/network_accessibility_prototype
uv run --project research/network_accessibility_prototype pytest research/network_accessibility_prototype/tests
```

The existing archived graph supports offline analysis. Reproduction commands should write to a **new, empty output directory** because the runners refuse to overwrite an existing run:

```powershell
uv run --python 3.12 --project research/network_accessibility_prototype accessbridge-network-prototype engine-v2 --output-dir research/network_accessibility_prototype/outputs/reproduction/engine-v2
uv run --python 3.12 --project research/network_accessibility_prototype accessbridge-network-prototype engine-v3 --output-dir research/network_accessibility_prototype/outputs/reproduction/engine-v3
uv run --python 3.12 --project research/network_accessibility_prototype accessbridge-network-prototype spatial-statistics --output-dir research/network_accessibility_prototype/outputs/reproduction/spatial-statistics
uv run --python 3.12 --project research/network_accessibility_prototype accessbridge-network-prototype fairml-assessment --output-dir research/network_accessibility_prototype/outputs/reproduction/fairml
uv run --python 3.12 --project research/network_accessibility_prototype accessbridge-network-prototype healthpredict-assessment --output-dir research/network_accessibility_prototype/outputs/reproduction/healthpredict
```

The Engine v2/v3 and spatial commands use validated local inputs. Building a replacement OSM network is a separate operation that requires a live Overpass request; it is not required for replaying calculations against the archived graph. A replacement graph may differ because the original raw OSM extract was not archived.

To prepare the static methods artifacts, use the `research:methods:prepare` script and the run IDs documented in the prototype README. The script defaults to `frontend/public/research-methods-v2/`, which matches the `/research-methods-v2/` URLs configured in `ResearchMethodsView.tsx` and its tests. The separate `frontend/public/research-methods/` directory is not referenced by the current component.

Successful regeneration of the same run ID or matching input/output checksums is not, by itself, evidence of independent reproduction. No independent reproduction of the raw OSM graph has been established.

## Input/output contracts and missing data

- Geographic rows are keyed by unique five-digit ZCTA identifiers and must match the study geometry set.
- The Phase 2 manifest identifies the study as 26 ZCTAs in Lucas County (FIPS `39095`); the research polygons are retained as supplied.
- The network engine validates local input manifests, graph CRS/units, selected facilities and demand locations, and run settings. Results represent network-path distance in meters with separate snap and reachability states.
- Null distance values are meaningful for failed snaps or unreachable routes and should not be replaced with zero.
- Spatial loaders verify the Phase 2 manifest, Engine v3 run ID, and Engine v3 result checksum before joining.
- FairML/HealthPredict assessments explicitly avoid fitted claims when outcomes, subgroup variables, sample sizes, or longitudinal inputs are insufficient.
- Frontend research loaders validate schemas, identifiers, numeric fields, and matching ZCTA sets before rendering; static data loading failures are surfaced separately from default-map behavior.

## Edge cases covered by existing tests

Inspected tests cover synthetic directed routing, edge-based snapping, disconnected directed components, separate snap failure and unreachable status, duplicate/co-located facility identifiers, population-weighted summaries, spatial-input matching, hand-checkable Gini/Lorenz values including zero-opportunity areas, and research-output generation. Test suites also exercise frontend research-data parsing and view behavior, according to the previously recorded frontend suite result.

## Methodological facts and limitations

- Network costs are distances, not travel times. Connector distances are straight-line approximations and do not verify a traversable road or driveway.
- The OSM network graph is archived and checksummed, but the original raw OSM extract is not; exact independent reconstruction of the source graph is therefore limited.
- Population weights are ACS estimates for complete ZCTAs, not individual observations and not population clipped to Lucas County. Three study ZCTAs cross county boundaries, and local study polygons differ from official Census boundaries in some locations.
- Spatial regressions are exploratory ecological cross-sections and non-causal.
- Local Moran and Gi* p-values are unadjusted for multiple comparisons.
- The 5 km opportunity and Hansen-style quantities count facility records; they do not encode validated facility capacity or realized healthcare access.
- The current FairML and HealthPredict results are readiness assessments. No empirical model, subgroup fairness result, or prediction has been validated.

## Focused methodological gap assessment

| Gap | Classification | Evidence and interpretation |
|---|---|---|
| Multiple-testing correction for local spatial tests | **C. Not implemented** | [`spatial_statistics.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/spatial_statistics.py), `_association`, reports local permutation p-values and uses nominal 0.05 labels; [`spatial_statistics_report.md`](../../research/network_accessibility_prototype/outputs/lucas_county/spatial_statistics/lucas-spatial-statistics-v1.0.0-fdca137c2a6f2a8f20fc/spatial_statistics_report.md) explicitly says values are unadjusted. |
| Sensitivity analysis for spatial weights | **C. Not implemented** | [`spatial_statistics.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/spatial_statistics.py), `_validated_weights`, uses Queen contiguity with nearest-centroid repair. No alternate weights definitions or sensitivity comparison are run. The separate network facility/snap sensitivity analysis is not spatial-weights sensitivity. |
| Spatial regression diagnostics | **B. Implemented but insufficiently validated** | [`spatial_statistics.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/spatial_statistics.py), `_spatial_regression`, enables `spat_diag=True` and Moran diagnostics for OLS and reports OLS residual Moran's I. It does not expose a comprehensive diagnostic suite for all OLS/lag/error models, and [`tests/test_spatial_statistics.py`](../../research/network_accessibility_prototype/tests/test_spatial_statistics.py) verifies output generation rather than inferential validity or robustness. |
| Disconnected network handling | **A. Implemented and tested** | [`engine_v2/pipeline.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/engine_v2/pipeline.py) reports snapped-but-unreachable origins separately from snap failures and records graph component diagnostics. [`tests/test_engine_v2.py`](../../research/network_accessibility_prototype/tests/test_engine_v2.py), `test_disconnected_components_are_reported_separately_from_failed_snaps`, covers a disconnected synthetic directed graph. |
| Population-weighted Gini treatment of zero-opportunity areas | **A. Implemented and tested** | [`spatial_statistics.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/spatial_statistics.py), `weighted_gini`/`lorenz_curve`, includes zero values with positive population weights; [`tests/test_spatial_statistics.py`](../../research/network_accessibility_prototype/tests/test_spatial_statistics.py) checks `[0, 10]` and the all-zero undefined-Gini case. Current spatial reporting defines the measure as area-level opportunity inequality. |
| Network distance validation across all 26 ZCTAs | **B. Implemented but insufficiently validated** | [`spatial_statistics.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/spatial_statistics.py), `load_spatial_inputs`, enforces an exact 26-ID join to Engine v3 origin results, and Engine v2 writes a result/status for each input origin. Synthetic hand-checkable routing tests validate algorithm behavior, but do not independently verify every real-world route or connector across all 26 ZCTAs; the missing raw OSM extract further limits this validation. |

## Outstanding work for stronger research credibility

Before making confirmatory claims, document and test multiple-testing control, alternative spatial weights, and fuller regression diagnostics; independently audit route and connector quality across the study ZCTAs; archive the raw OSM source extract or a reconstructable source snapshot if licensing permits; validate capacities and service-specific demand before supply-demand measures; and obtain appropriate longitudinal or individual-level outcomes and ethically usable subgroup data before empirical FairML/HealthPredict work.

# Lucas County network accessibility prototype

This isolated, reproducible prototype tests whether directed road-network distance adds information to AccessBridge's existing straight-line HRSA proximity measure. It is not connected to the production API or MapLibre frontend and does not change existing datasets, manuscript files, or the frozen `20261111T233311Z` snapshot.

## Architecture

- `src/accessbridge_network_prototype/analysis.py` validates the pinned HRSA and ACS inputs, validates and loads the locally archived network graph, applies explicit snapping rules, and compares AccessX network routes with Haversine distance for the same selected origin-destination pair.
- `src/accessbridge_network_prototype/cli.py` provides separate `build-network` and offline `analyze` commands. Analysis does not query OSM.
- `inputs/lucas_county/` contains the new HRSA vintage, archived ACS population table, extracted demand locations, and their provenance manifests. The OSM drive graph is stored in its own versioned subdirectory with separate file checksums.
- `tests/` exercises source integrity, facility filtering, snapping, unreachable origins, route directionality, and machine-readable provenance using small synthetic networks.
- `outputs/lucas_county/<run-id>/` contains an immutable JSON result and human-readable distance comparison report.

## Upstream dependency

The prototype pins AccessX to reviewed commit [`c971f081bef01d7e0d329860df6c0fd5bb1bdfc7`](https://github.com/TransformTransport/accessX/tree/c971f081bef01d7e0d329860df6c0fd5bb1bdfc7), release `0.1.1`, licensed under MIT. AccessX is alpha software; the adapter and synthetic tests are intended to detect API or behavior changes. The implementation uses AccessX `build_network`, `save_graph`, `load_graph`, and `compute_nearest_poi_cost`; it does not call AccessX 2SFCA/E2SFCA functions. The `uv.lock` file records the resolved dependency set.

## Inputs and selection

### Healthcare facilities

The analysis uses only the explicitly new HRSA CSV downloaded 2026-12-15. It selects records for Lucas County (FIPS 39095) with `Site Status Description = Active`, `Health Center Type = Federally Qualified Health Center (FQHC)`, and current `Health Center Type Description = Service Site`. Permanent, Seasonal, and Mobile records are retained as individual destinations and reported with their types; co-located records are not deduplicated by coordinate. Identifiers remain the HRSA `BPHC Assigned Number`.

The current source classifies the selected location types as 17 Permanent, 10 Seasonal, and 14 Mobile. It does not establish hours, capacity, appointments, eligibility, or whether a Seasonal/Mobile location operates on any particular travel date. See `inputs/lucas_county/hrsa_source_manifest.json`; it documents how this new vintage differs from the frozen November 11 source.

### Population demand

Demand locations are the 26 existing ZCTA internal-point coordinates used by the research map. The population weights are 2019–2023 ACS 5-year B01003 total-population estimates, archived in the official Census Bureau table-based summary file. B01003 margins of error are retained in the JSON output but are not propagated through the network summary. Counts are for complete ZCTAs, not counts clipped to Lucas County boundaries.

### Road graph

The first graph is a directed OSM motor-vehicle network created with the pinned AccessX version using a 3 km buffer around the 26 ZCTA study polygons and projected to EPSG:26917. The source retrieval timestamp, OSM attribution, build settings, node/edge counts, and each archived GeoPackage checksum are recorded in `inputs/lucas_county/network/network_manifest.json`. The graph is the reproducible local input; the analysis command needs no live OSM request. Building a new graph requires access to the configured public Overpass endpoint. OSM-derived data is attributed to OpenStreetMap contributors and subject to ODbL 1.0.

## Method

- For each ZCTA, AccessX finds the nearest reachable facility on the directed graph and routes by shortest accumulated OSM edge `length` (meters). The graph preserves one-way direction. This is a driving-distance proxy, not travel time.
- Demand origins are snapped only when within 1,000 m of a graph node; facilities are snapped only when within 500 m. Failed origin and facility snaps are listed separately.
- Origins that snap but have no facility route within the 100,000 m cutoff are reported separately as `unreachable_within_cost_cutoff`. The cutoff is explicit; it is not interpreted as proof of absolute disconnection from every possible road network.
- The straight-line comparator is calculated from each origin to the exact facility selected by network routing, so each comparison uses the same origin-destination pair. The independently nearest straight-line facility is included as context.
- AccessX route cost is between snapped graph nodes. Origin and facility snap distances are reported separately and are also added to produce a connector-inclusive point-to-point distance.
- Population-weighted summaries use ACS B01003 weights only for network-reachable origins. The reachability percentage uses all 26 demand-location population estimates.
- No 2SFCA/E2SFCA is calculated: facility supply capacity and service-specific demand definitions have not been documented and validated.

Snap thresholds, road-mode choice, whole-ZCTA population weighting, and the inclusion of Seasonal/Mobile locations are prototype assumptions to review before interpretation or policy use.

## Reproduce

From the repository root, install the pinned environment:

```powershell
uv sync --project research/network_accessibility_prototype
```

Run the automated tests:

```powershell
uv run --project research/network_accessibility_prototype pytest research/network_accessibility_prototype/tests
```

Create the initial archived graph once (requires a public Overpass connection):

```powershell
uv run --project research/network_accessibility_prototype accessbridge-network-prototype build-network
```

Run the analysis from pinned local inputs (offline after graph creation):

```powershell
uv run --project research/network_accessibility_prototype accessbridge-network-prototype analyze
```

An analysis run refuses to overwrite an existing run directory. Its identifier is derived from source checksums, graph identity, method settings, the analysis-code checksum, and the dependency-lock checksum. Outputs include `accessibility_results.json` and `comparison_report.md`.

### Reproduce facility and snapping sensitivity

Run the sensitivity analysis from the same validated local inputs and archived graph:

```powershell
uv run --project research/network_accessibility_prototype accessbridge-network-prototype sensitivity
```

This command is offline; it makes no OSM requests. It keeps the original baseline result and report read-only, verifies that the recomputed all-class baseline agrees with the preserved distance results, and refuses to overwrite an existing deterministic output directory. Outputs are placed in `outputs/lucas_county/sensitivity_analysis/sensitivity-<run-id>/`.

The facility scenarios use the same Active + FQHC + `Service Site` source filters: Permanent + Seasonal + Mobile, Permanent + Seasonal, and Permanent only. They retain each BPHC identifier, including co-located records. Separate one-factor-at-a-time snap sweeps use 250, 500, 1,000, and 2,000 m: origin thresholds vary with the facility threshold held at 500 m, and facility thresholds vary with the origin threshold held at 1,000 m. A wider threshold is not treated as inherently better; failed snaps and snapped-but-unreachable origins remain separate outcomes.

Outputs include a Markdown report, machine-readable scenario JSON, facility-class and threshold comparison CSVs, a ZCTA-level CSV, three PNG figures, and `provenance_manifest.json` with source, graph, code, lockfile, baseline, and output checksums. Scenario IDs hash canonical settings and relevant input checksums. Distribution summaries use reachable ZCTAs only; unweighted percentiles use linear interpolation, and population-weighted percentiles use the inverse weighted empirical CDF (the smallest observed distance whose cumulative population weight reaches the requested quantile). Weighted means use ACS B01003 estimates. The ZCTA table compares network distance including connectors with straight-line distance to the same network-selected facility.

## Expanded accessibility engine v3

Engine v3 is a separate, additive run; it does not rewrite the v2 output directory or Phase 2 data. It reuses the already validated HRSA/ACS inputs and the locally archived, checksummed directed driving graph. The analysis command makes no network requests:

```powershell
uv run --project research/network_accessibility_prototype accessbridge-network-prototype engine-v3
```

By default, immutable artifacts are written beneath `outputs/lucas_county/engine_v3/<run-id>/`. The run ID hashes canonical method settings, source and graph checksums, code checksums, and the dependency lockfile. Existing run directories are never overwritten.

The supported outputs are nearest-facility directed network path distance, cumulative facility-record opportunities within 2.5/5/10 km, count-based Hansen-style exponential-decay potential at the same sensitivity scales, population-weighted summaries, and explicitly labelled zero-opportunity distance gaps. A ZCTA centroid is a demand-location proxy and each complete ZCTA ACS estimate is its weight. The distance thresholds are evaluated at those ZCTA demand points; this release does not produce spatial catchment polygons or travel-time isochrones.

The engine includes generic 2SFCA/E2SFCA calculation kernels that require supplied, validated demand and facility-capacity data. It does **not** calculate these measures for Lucas County: the archived HRSA rows have no defensible service-capacity variable, and total ZCTA population is not validated service-specific demand. It likewise does not produce travel-time isochrones, walk/cycle networks, or underserved classifications. The graph has incomplete posted-speed tags but no validated edge travel-time profile; facility record counts are not capacity. These measures are marked unsupported in the machine-readable output rather than estimated from unsupported assumptions.

To publish the compact, precomputed results to the optional existing research dashboard, pass the exact run ID printed by the command:

```powershell
cd frontend
npm run research:engine-v3:prepare -- lucas-engine-v3.0.0-<20-hex-run-hash>
```

The preparation step verifies the engine output checksums, validates all three 26-ZCTA scenario sets, and derives compact static JSON under `frontend/public/research-engine-v3/`. Pairwise cost matrices and graph/edge files are excluded. It refuses to overwrite existing frontend research artifacts. Engine v3 loads in the dashboard only after a user explicitly selects **Load Engine v3 results**; Engine v2 remains the default research view.

## Versioned edge-snapping engine

The separately versioned `engine-v2` pipeline validates the existing 26-ZCTA study definition against the 2020 Census Gazetteer, ZCTA-county land relationship, and official 2020 TIGER/Line ZCTA and county boundaries. The Census source files are archived and checksum-pinned under `inputs/lucas_county/engine_v2/geography/`; the ZCTA TIGER/Line ZIP is large (about 528 MB). It reports local-versus-official polygon differences but does not silently change the original study geography or population assignment.

Run the new engine from archived local inputs:

```powershell
uv run --project research/network_accessibility_prototype accessbridge-network-prototype engine-v2
```

The command downloads and archives only the official Census geography inputs on its first run; subsequent runs validate those local checksums. Network routing uses the existing archived, directed OSM drive graph and makes no live OSM request. The new outputs are written to `outputs/lucas_county/engine_v2/lucas-engine-v2-<run-id>/` and refuse to overwrite an existing run. Run IDs hash canonical settings and all relevant input checksums.

The engine snaps points to directed drivable edge geometries and inserts virtual locations at edge positions. For reciprocal edges with the same endpoints and geometry, the virtual location is shared across both directions; one-way edges remain directed. The straight-line origin/facility connectors are kept separate from network path length and are not validated driveway, pedestrian, or barrier crossings. Snap distances over 250 m are flagged for review and the scenario's existing snap threshold is not raised to avoid failures. The output includes geographic comparison, graph coverage, all eligible network edges, snap/connector/route GeoJSON, distance and geography CSVs, a JSON report, and static figures. GeoJSON geometries use RFC 7946 longitude/latitude coordinates.

The engine's core distance summaries and facility/snap sensitivity results are recomputed from the same ZCTA-level engine rows. Population weights remain complete-ZCTA ACS totals; 424,963 is not a Lucas County-resident population count. 43547's route difference is reported separately from its local/official polygon mismatch; 43620's very small straight-line denominator makes its ratio unstable; and 43412's long connector remains an unverified straight-line connection. Distances are geographic proximity measures, not travel time or realized healthcare access.

## Limitations

This ecological prototype measures geographic distance to selected HRSA-listed locations, not access to a service. It does not model travel time, transit, capacity, service availability, affordability, eligibility, appointments, or realized utilization. The road graph may omit private roads, closures, turn restrictions, and other routing constraints. Census ZCTA totals can include population outside the county where boundaries cross county lines; ACS uncertainty is not propagated. Facility schedule status and equivalence of Seasonal/Mobile sites remain research questions.

## Spatial statistics, equity, FairML, and HealthPredict

These are separate, versioned research modules built on validated Phase 2 indicators and Engine v3 results. They do not modify Engine v2/v3, Phase 2, the frozen November 11, 2026 snapshot, or production API data.

### Spatial statistics and equity

Run the spatial analysis with the pinned Phase 2 and Engine v3 inputs:

```powershell
uv run --python 3.12 --project research/network_accessibility_prototype accessbridge-network-prototype spatial-statistics
```

The module calculates global Moran's I, Local Moran's I (LISA), and Getis-Ord Gi* with permutation inference; Queen-contiguity weights are row-standardized for Moran and binary for Gi*. It repairs any isolated polygon by linking it to its nearest centroid neighbor and records that choice. It also produces a population-weighted Lorenz curve and Gini for Engine v3 facility-record counts within 5 km, poverty-quartile comparisons, exploratory Spearman relationships, and OLS/spatial-lag/spatial-error ecological regression summaries.

The regression models use diabetes prevalence as the area-level outcome, with poverty and Engine v3 facility-record opportunities as predictors. With only 26 ZCTAs, these fits and the many local tests are exploratory, non-causal, and not suitable for individual-risk inference. Local p-values are not adjusted for multiplicity. Facility counts are not provider capacity, and complete-ZCTA population weighting is not a Lucas County resident count.

### FairML explainability

```powershell
uv run --python 3.12 --project research/network_accessibility_prototype accessbridge-network-prototype fairml-assessment
```

Reusable functions in `fairml.py` support cross-validated dummy, regularized linear/logistic, and random-forest comparisons; regression and classification metrics; cross-validated permutation importance; model-agnostic SHAP attributions; subgroup performance and demographic-parity/equal-opportunity comparisons; and explicit-group Kamiran-Calders reweighing. They require a clearly specified outcome, adequate independent rows, and valid subgroup labels. The current 26-area ecological bundle lacks individual-level labels and appropriate protected/subgroup attributes, so the assessment intentionally reports readiness only and does not fit or publish predictive/fairness performance.

### HealthPredict

```powershell
uv run --python 3.12 --project research/network_accessibility_prototype accessbridge-network-prototype healthpredict-assessment
```

Reusable methods include cross-validated regression and binary-risk comparisons, out-of-fold Brier/reliability-bin calibration, and expanding-window one-step forecasts against a last-observation baseline. Forecast inputs must have unique, increasing observations at a regular cadence with no gaps. The current bundle has one cross-section and no longitudinal health outcome series or individual clinical labels; therefore, no predictive performance or individual risk is reported.

### Static dashboard artifacts

After producing the spatial output, prepare the checksum-verified JSON summaries and reports without replacing earlier dashboard artifacts:

```powershell
npm --prefix frontend run research:methods:prepare -- <spatial-run-id> lucas-fairml-assessment-v1.0.0-5b9c6a9bc02c0d7a1b78 lucas-healthpredict-readiness-v1.0.0-68d6c90e7ec2b9d048ae research-methods-v2
```

The preparation script validates run IDs and provenance checksums, refuses to overwrite an existing destination, and omits source data, the network graph, and pairwise cost matrices. The AccessBridge dashboard exposes these precomputed artifacts only through **Research insights → Spatial statistics & Health equity**; the main navigation and default map remain unchanged.

# Algorithms and methods

## Scope and interpretation

This document describes implemented methods, not a claim that every method has independent empirical validation. The analyses operate on area-level ZCTAs. Geographic distance is not travel time, provider capacity, healthcare availability, realized access, or an individual health outcome.

The network engines use a newer HRSA prototype input vintage than the frozen Phase 2 snapshot. They are separate research runs; they do not overwrite or extend the frozen snapshot in place.

## 1. Straight-line geographic distance

**Implementation:** [`analysis.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/analysis.py), `haversine_distance_m`; Engine v2 comparison logic in [`engine_v2/pipeline.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/engine_v2/pipeline.py).

The implementation uses the Haversine great-circle formula on latitude/longitude coordinates:

\[
a=\sin^2(\Delta\phi/2)+\cos(\phi_1)\cos(\phi_2)\sin^2(\Delta\lambda/2),
\qquad d=2R\arcsin(\sqrt{a}).
\]

Inputs are an origin and facility coordinate; output is meters. Thus, although sometimes informally called a straight-line or Euclidean comparison, the geographic implementation is Haversine, not planar Euclidean distance. For Engine v2's paired comparison, the origin is compared to the same facility selected by network routing.

**Assumptions and limits:** Coordinates represent points, not full service areas. Great-circle distance ignores the road network, barriers, mode, traffic, and travel time.

## 2. Directed road-network shortest-path distance

**Implementation:** [`engine_v2/pipeline.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/engine_v2/pipeline.py) and shared input/routing code in [`analysis.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/analysis.py).

The archived graph is a directed motor-vehicle road graph. For a snapped origin \(o\) and facility \(f\), routing minimizes the sum of edge `length` costs over directed paths:

\[
d_G(o,f)=\min_{p:o\leadsto f}\sum_{e\in p}\operatorname{length}(e).
\]

The cost is distance in meters, not time. Engine v2 uses Dijkstra shortest paths on a graph with virtual split points on edges; the one-way direction of the graph is retained. The run applies a 100,000 m network-cost cutoff. A path absent within the cutoff is reported as unreachable within the cutoff, not as proof that no real-world route exists.

**Assumptions and limits:** The graph represents archived OSM driving roads, not validated walking or cycling networks. Its raw OSM source extract is not archived, limiting exact independent reconstruction of the same graph.

## 3. Origin and facility connectors

**Implementation:** [`analysis.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/analysis.py) and [`engine_v2/pipeline.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/engine_v2/pipeline.py).

Input points are projected to the graph CRS. Engine v2 projects each point to the nearest eligible edge and inserts virtual locations into the split graph. The straight-line point-to-edge connector is recorded separately. Origin and facility snap limits are 1,000 m and 500 m, respectively.

For a selected pair:

\[
d_{\mathrm{connector-inclusive}}
=d_{\mathrm{origin connector}}+d_G+d_{\mathrm{facility connector}}.
\]

Failed origin snaps, failed facility snaps, and snapped origins without a route within the cutoff are distinct states.

**Assumptions and limits:** The connector segments are straight-line approximations. They do not establish that a traversable road, driveway, entrance, or legal connection exists. Their sum must not be interpreted as a verified door-to-door route.

## 4. Population-weighted accessibility summaries

**Implementation:** [`engine_v2/pipeline.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/engine_v2/pipeline.py), including `_weighted_summary`; Engine v3 aggregation is in the package's Engine v3 pipeline.

For reachable ZCTAs \(i\), a population-weighted mean network distance is:

\[
\bar d_w=\frac{\sum_{i\in R} P_i d_i}{\sum_{i\in R}P_i},
\]

where \(P_i\) is the ACS B01003 complete-ZCTA population estimate and \(R\) is the set with a reported reachable route. Reachable and total population estimates and failed/unreachable origin counts are reported separately. Population weights are not clipped to the Lucas County boundary.

Engine v3 also reports counts of HRSA site records within selected network-distance cutoffs and a count-based exponential decay potential of the form, implemented in [`advanced_accessibility.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/advanced_accessibility.py):

\[
H_i(s)=\sum_{j\in J_i}\exp(-d_{ij}/s),
\]

where \(J_i\) is the set of routed facility records considered and \(s\) is a documented distance decay scale. This is a count-based potential, not a capacity-adjusted Hansen measure or an estimate of realized healthcare access.

**Assumptions and limits:** Each HRSA site record is treated as one opportunity; validated provider capacity, hours, appointments, and service-specific demand are unavailable. Complete-ZCTA population weights are ecological estimates.

## 5. Queen-contiguity spatial weights

**Implementation:** [`spatial_statistics.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/spatial_statistics.py), `_validated_weights`.

Two polygons are Queen neighbors when they share at least one boundary point. Weights are row-standardized for Moran analyses. If the geometry has an island, the implementation adds a symmetric link to its nearest centroid neighbor; the repaired island identifiers are recorded. Gi* is run with binary weights.

**Assumptions and limits:** Inference depends on the chosen polygon geometry and weights definition. The nearest-centroid repair is an explicit modeling decision, not a discovered geographic adjacency. No alternative-weights sensitivity analysis is implemented.

## 6. Global Moran's I

**Implementation:** `spatial_statistics.py`, `_association`, using PySAL `esda.Moran`.

For values \(x_i\), spatial weights \(w_{ij}\), mean \(\bar x\), and \(S_0=\\sum_i\\sum_jw_{ij}\):

\[
I=\frac{n}{S_0}
\frac{\sum_i\sum_j w_{ij}(x_i-\bar x)(x_j-\bar x)}
{\sum_i(x_i-\bar x)^2}.
\]

The current run uses 999 permutations and seed `20261215`; the output includes the statistic and permutation inference. The analysis is exploratory and area-level.

## 7. Local Moran's I (LISA)

**Implementation:** `spatial_statistics.py`, `_association`, using PySAL `esda.Moran_Local`.

Local Moran statistics assess association between each area's deviation from the mean and the weighted deviations of its neighbors. The implementation reports local \(I_i\), a standardized score where defined, a permutation p-value, and high-high, low-low, high-low, or low-high quadrant labels. A cluster is marked significant at the nominal 0.05 threshold.

**Assumptions and limits:** Local permutation p-values are not corrected for multiple comparisons. Labels are exploratory and should not be treated as confirmatory findings.

## 8. Getis-Ord Gi*

**Implementation:** `spatial_statistics.py`, `_association`, using PySAL `esda.G_Local` with `star=True`, binary weights, and permutations.

The method returns local standardized Gi* scores and permutation p-values; positive and negative nominally significant scores are labeled hot and cold spots. The result depends on the binary Queen-neighbor graph and island repair.

**Assumptions and limits:** No multiplicity correction or spatial-weights sensitivity is implemented. A hot/cold label is a descriptive local clustering result, not a causal or clinical classification.

## 9. Population-weighted Lorenz curve and Gini coefficient

**Implementation:** `spatial_statistics.py`, `lorenz_curve` and `weighted_gini`.

Areas are sorted by accessibility value. The Lorenz output pairs cumulative population share with cumulative population-weighted opportunity share. The implementation computes:

\[
G_w=\frac{\sum_i\sum_j P_iP_j|x_i-x_j|}
{2(\sum_iP_i)^2\bar{x}_w},
\qquad
\bar{x}_w=\frac{\sum_iP_ix_i}{\sum_iP_i}.
\]

Zero-opportunity areas are retained as zero values when their population weights are positive. Negative/non-finite values and invalid weights are rejected. If every area has zero opportunity, the Lorenz opportunity share is all zero and Gini is undefined (`null`).

**Assumptions and limits:** This is inequality across area-level opportunity counts weighted by complete-ZCTA populations. It is not a person-level distribution of realized access or provider capacity.

## 10. OLS, spatial lag, and spatial error regression

**Implementation:** `spatial_statistics.py`, `_spatial_regression`, using `spreg.OLS`, `spreg.ML_Lag`, and `spreg.ML_Error`.

The current exploratory cross-section uses diabetes prevalence as the outcome and standardized poverty rate and 5 km network facility-record opportunity count as predictors. OLS is fit with spatial diagnostics enabled; the implementation reports OLS residual Moran's I. Maximum-likelihood spatial lag and spatial error models are also fit and summarized alongside OLS.

**Assumptions and limits:** There are only 26 ecological observations. Coefficients describe area-level associations, not individual-level risks or causal effects. Full residual, specification, and robustness diagnostics are not implemented for all models; nominal p-values are sensitive to assumptions and the selected weights. The reports explicitly characterize these results as exploratory and non-causal.

## Source vintages

- Phase 2 indicators and geography: frozen source snapshot `20261111T233311Z`.
- ACS: 2019–2023 five-year estimates.
- CDC PLACES: 2025 release, modeled 2023 BRFSS estimates.
- Network prototype HRSA input: separately retrieved December 15, 2026.
- Network graph: archived OSM drive graph version `lucas-county-osm-drive-20261215`; raw OSM extract not archived.

See the [`research/network_accessibility_prototype/README.md`](../../research/network_accessibility_prototype/README.md) and run-specific manifests for the operational details and checksums.

## Consolidated verification classifications

- **Directed shortest paths, snapping, connector arithmetic, and disconnected origins:** Independently verified through synthetic fixtures and an all-26-row output arithmetic check. Classified **independently verified** for implementation behavior; real-world traversability remains unverified.
- **Population-weighted distance summaries:** Independently recomputed from 26 complete-ZCTA populations and matched the saved summary. Classified **independently verified** for the formula and weighting code, with ecological population limitations.
- **Queen weights and Global Moran's I:** Independently checked against a 2x2 grid and manual matrix formula. Classified **independently verified** for the formula and row standardization.
- **Local Moran's I and Gi*:** Implemented and tested in the 26-ZCTA pipeline, but multiple-testing correction is **not implemented**. Classified **partially validated or exploratory**.
- **Weighted Gini and Lorenz curve:** Independently checked for unequal weights, equal weights, all-zero values, and a single observation. Classified **implemented and independently verified** for the calculation, but it is not an individual-level access measure.
- **OLS, spatial lag, and spatial error:** OLS coefficients, R², and residual Moran's I were independently compared with NumPy calculations. The models are **partially validated/exploratory**; full diagnostics, convergence robustness, and causal interpretation are not established.

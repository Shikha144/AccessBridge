# Lucas County network accessibility sensitivity analysis

- **Analysis run ID:** `lucas-sensitivity-f3c879d8a3c53991726a`
- **Execution time (UTC):** `2026-12-15T17:33:18.281540Z`
- **Study area:** Lucas County, Ohio (FIPS 39095), 26 ZCTAs
- **Distance units:** meters in machine-readable outputs; kilometers in summary tables
- **AccessX:** `0.1.1` at commit `c971f081bef01d7e0d329860df6c0fd5bb1bdfc7`
- **Network graph:** `lucas-county-osm-drive-20261215` (`6fad8c9905b71244a7171ceaef761a0bcf2cd2550de6a330d9bd84e01871bdc7`)

Distances describe a directed motor-vehicle shortest path by OSM edge length, not travel time or realized healthcare access.

## Baseline and facility-class sensitivity

All scenarios apply the same Active + FQHC + current `Service Site` + Lucas County filters. Look-Alikes are excluded. Facility records are counted and routed independently by BPHC identifier, including records with shared coordinates. Classes do not imply capacity, hours, or availability.

| Facility scenario | Eligible (Permanent / Seasonal / Mobile) | Snapped / failed | Reachable / snapped-unreachable origins | Weighted path (km) | Weighted network + connectors (km) | Weighted straight line to selected site (km) | Network / straight-line | Δ network + connectors vs baseline (km) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Permanent + Seasonal + Mobile | 17 / 10 / 14 (41) | 41 / 0 | 26 / 0 (0 origin snap failures) | 4.680 | 4.920 | 3.919 | 1.255x | +0.000 |
| Permanent + Seasonal | 17 / 10 / 0 (27) | 27 / 0 | 26 / 0 (0 origin snap failures) | 4.689 | 4.934 | 3.935 | 1.254x | +0.014 |
| Permanent only | 17 / 0 / 0 (17) | 17 / 0 | 26 / 0 (0 origin snap failures) | 6.445 | 6.665 | 5.414 | 1.231x | +1.745 |

### Distributional summaries

Percentiles and means are calculated over reachable ZCTAs only. Unweighted quantiles use NumPy's linear interpolation. Population-weighted percentiles use the inverse weighted empirical CDF: sort observed distances and choose the first value whose cumulative ACS population weight reaches the requested fraction of total reachable weight. Weighted means are arithmetic means weighted by ACS total-population estimates. These describe ZCTA-level distance distributions, not within-ZCTA individuals.

| Scenario | Measure | n | Population weight sum | Min (km) | P25 (km) | Median (km) | P75 (km) | Max (km) | Mean (km) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Permanent + Seasonal + Mobile | network path; unweighted | 26 | 424,963 | 0.000 | 1.602 | 5.071 | 9.376 | 23.145 | 6.656 |
| Permanent + Seasonal + Mobile | network path; population weighted | 26 | 424,963 | 0.000 | 0.692 | 3.994 | 5.851 | 23.145 | 4.680 |
| Permanent + Seasonal + Mobile | network including connectors; unweighted | 26 | 424,963 | 0.107 | 1.719 | 5.333 | 9.548 | 23.297 | 6.959 |
| Permanent + Seasonal + Mobile | network including connectors; population weighted | 26 | 424,963 | 0.107 | 0.882 | 4.102 | 6.034 | 23.297 | 4.920 |
| Permanent + Seasonal + Mobile | straight line same destination; unweighted | 26 | 424,963 | 0.015 | 1.270 | 3.963 | 8.313 | 17.674 | 5.515 |
| Permanent + Seasonal + Mobile | straight line same destination; population weighted | 26 | 424,963 | 0.015 | 0.619 | 3.458 | 5.010 | 17.674 | 3.919 |
| Permanent + Seasonal | network path; unweighted | 26 | 424,963 | 0.000 | 1.602 | 5.071 | 9.376 | 23.145 | 6.663 |
| Permanent + Seasonal | network path; population weighted | 26 | 424,963 | 0.000 | 0.692 | 3.994 | 6.052 | 23.145 | 4.689 |
| Permanent + Seasonal | network including connectors; unweighted | 26 | 424,963 | 0.107 | 1.719 | 5.357 | 9.548 | 23.297 | 6.971 |
| Permanent + Seasonal | network including connectors; population weighted | 26 | 424,963 | 0.107 | 0.882 | 4.102 | 6.273 | 23.297 | 4.934 |
| Permanent + Seasonal | straight line same destination; unweighted | 26 | 424,963 | 0.015 | 1.270 | 4.137 | 8.313 | 17.674 | 5.529 |
| Permanent + Seasonal | straight line same destination; population weighted | 26 | 424,963 | 0.015 | 0.619 | 3.458 | 5.010 | 17.674 | 3.935 |
| Permanent only | network path; unweighted | 26 | 424,963 | 0.000 | 2.940 | 7.260 | 10.727 | 23.145 | 7.641 |
| Permanent only | network path; population weighted | 26 | 424,963 | 0.000 | 2.785 | 5.839 | 9.150 | 23.145 | 6.445 |
| Permanent only | network including connectors; unweighted | 26 | 424,963 | 0.107 | 3.111 | 7.389 | 11.155 | 23.297 | 7.930 |
| Permanent only | network including connectors; population weighted | 26 | 424,963 | 0.107 | 2.938 | 6.073 | 9.276 | 23.297 | 6.665 |
| Permanent only | straight line same destination; unweighted | 26 | 424,963 | 0.015 | 2.365 | 5.855 | 8.554 | 17.674 | 6.354 |
| Permanent only | straight line same destination; population weighted | 26 | 424,963 | 0.015 | 2.339 | 4.901 | 8.578 | 17.674 | 5.414 |

## Snapping-threshold sensitivity

Threshold sweeps change one limit at a time: origin limits vary with the facility limit held at 500 m; facility limits vary with the origin limit held at 1,000 m. Origin and facility thresholds are not interchangeable. Distances include the snap connectors created by the selected thresholds.

| Configuration | Origin limit (m) | Facility limit (m) | Origin snaps / failures | Facility snaps / failures | Reachable / snapped-unreachable origins | Reachable population / total | Weighted path (km) | Weighted network + connectors (km) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| origin_250m_facility_fixed_500m | 250 | 500 | 20 / 6 | 41 / 0 | 20 / 0 | 366,817 / 424,963 | 3.394 | 3.581 |
| origin_500m_facility_fixed_500m | 500 | 500 | 22 / 4 | 41 / 0 | 22 / 0 | 406,933 / 424,963 | 4.233 | 4.444 |
| origin_1000m_facility_fixed_500m | 1,000 | 500 | 26 / 0 | 41 / 0 | 26 / 0 | 424,963 / 424,963 | 4.680 | 4.920 |
| origin_2000m_facility_fixed_500m | 2,000 | 500 | 26 / 0 | 41 / 0 | 26 / 0 | 424,963 / 424,963 | 4.680 | 4.920 |
| facility_250m_origin_fixed_1000m | 1,000 | 250 | 26 / 0 | 41 / 0 | 26 / 0 | 424,963 / 424,963 | 4.680 | 4.920 |
| facility_500m_origin_fixed_1000m | 1,000 | 500 | 26 / 0 | 41 / 0 | 26 / 0 | 424,963 / 424,963 | 4.680 | 4.920 |
| facility_1000m_origin_fixed_1000m | 1,000 | 1,000 | 26 / 0 | 41 / 0 | 26 / 0 | 424,963 / 424,963 | 4.680 | 4.920 |
| facility_2000m_origin_fixed_1000m | 1,000 | 2,000 | 26 / 0 | 41 / 0 | 26 / 0 | 424,963 / 424,963 | 4.680 | 4.920 |

### Practical interpretation

- A smaller limit rejects origins or facilities farther from a graph node; these are reported as failed snaps rather than routed using a hidden fallback.
- A larger limit may allow more features to snap, but can add a longer straight connector to a road node and may attach a point to a geographically near but functionally unsuitable road. It is not necessarily a better assumption.
- The distance-weighted results may change when a facility is excluded or a snapped destination changes. No facility class is assigned an availability or capacity weight.

## ZCTA-level comparison

The CSV includes all ZCTAs for every facility-class scenario. The comparison is network distance including origin/facility snap connectors minus Haversine distance to that same network-selected facility. Relative excess is difference divided by that straight-line distance; small denominators can produce large ratios.

| Scenario | Largest absolute difference | Largest relative ratio |
|---|---|---|
| Permanent + Seasonal + Mobile | 43547: 5.623 km (network 23.297 km; straight 17.674 km) | 43620: 7.26x (straight 0.015 km) |
| Permanent + Seasonal | 43547: 5.623 km (network 23.297 km; straight 17.674 km) | 43620: 7.26x (straight 0.015 km) |
| Permanent only | 43547: 5.623 km (network 23.297 km; straight 17.674 km) | 43620: 7.26x (straight 0.015 km) |

### Figures and captions

1. `facility_scenario_distances.png` compares population-weighted network distance including connectors with straight-line distance to the same network-selected facility. Values and units are printed on each bar; the distance axis starts at zero.
2. `snap_threshold_sensitivity.png` shows separate origin and facility threshold sweeps. The fixed threshold is stated in each panel; distance and reachable-origin series use labeled axes and distinct marker shapes.
3. `zcta_distance_scatter.png` compares the two distances for each baseline ZCTA. The diagonal is equal distance; color denotes ZCTA population estimate, not individual access.

## Reproducibility and limitations

The top-level analysis ID is `lucas-sensitivity-f3c879d8a3c53991726a`. Each scenario ID hashes its canonical configuration, all source/graph checksums, analysis-code checksum, and dependency-lock checksum. Execution time is recorded separately and does not affect identifiers. The provenance manifest lists checksums for every generated file.

The graph is the existing local OSM archive; no OSM request is made by this analysis. The graph is a directed drive network weighted only by edge length. No travel-time conversion, road-speed assumption, capacity estimate, 2SFCA/E2SFCA, or causal interpretation is used. ACS estimates are for complete ZCTAs, and their margins of error are not propagated. These are ecological summaries; they do not establish an individual's route, service eligibility, appointment availability, operating schedule, or realized access.

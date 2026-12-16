# Lucas County healthcare network accessibility engine v2

- **Run ID:** `lucas-engine-v2.0.0-e02baa2c0932b3123236`
- **Execution UTC:** `2026-12-15T18:38:39.771581Z`
- **Engine version:** `2.0.0`
- **Network graph ID:** `6fad8c9905b71244a7171ceaef761a0bcf2cd2550de6a330d9bd84e01871bdc7`
- **Origins:** 26 complete ZCTAs
- **ACS weight sum:** 424,963

> The ACS total is the sum of population estimates for 26 complete ZCTAs selected by largest land-area overlap; it is not the population residing within Lucas County. All distances are geographic distances, not travel times or measures of realized healthcare access.

## Baseline distances

| Measure | Population-weighted mean | Population-weighted median | P25 | P75 |
|---|---:|---:|---:|---:|
| network path (km) | 4.813 | 4.066 | 1.837 | 5.981 |
| network including connectors (km) | 4.982 | 4.131 | 2.057 | 6.149 |
| straight line same destination (km) | 3.915 | 3.458 | 0.619 | 5.010 |

Network path distance is measured only between points snapped onto the directed road graph. The origin and facility connector distances are reported separately and are added only for the connector-inclusive distance. Connector segments are straight-line approximations; neither driveway access nor barrier crossing has been verified.

## Geographic validation

- Gazetteer points matched all 26 demand coordinates: **True**.
- Gazetteer points fell inside the official Lucas County boundary: **True**.
- Largest-overlap county assignment matched all 26 selected ZCTAs: **True**.
- ZCTAs crossing county boundaries: **3**; complete-ZCTA ACS weight sum in these ZCTAs: **29,627** (not an estimate of out-of-county residents).
- Maximum local-versus-official boundary symmetric difference: **56.00%** of official polygon area.

The local study polygons are generalized and can differ materially from official 2020 Census geometry. The graph remains the archived graph built from the existing study polygons; this run does not replace or rebuild it.

## Facility-class and snap sensitivity

| Scenario | Eligible facilities P/S/M | Snapped / failed facilities | Reachable origins / population | Weighted path (km; change vs all-class) | Network + connectors (km; change) | Straight line (km; change) |
|---|---:|---:|---:|---:|---:|---:|
| Permanent + Seasonal + Mobile | 17 / 10 / 14 | 41 / 0 | 26 / 424,963 | 4.813 (0.000) | 4.982 (0.000) | 3.915 (0.000) |
| Permanent + Seasonal | 17 / 10 / 0 | 27 / 0 | 26 / 424,963 | 4.825 (0.013) | 4.998 (0.016) | 3.931 (0.015) |
| Permanent only | 17 / 0 / 0 | 17 / 0 | 26 / 424,963 | 6.476 (1.663) | 6.611 (1.629) | 5.414 (1.499) |

| Scenario | Origin limit | Facility limit | Origins snapped / failed | Facilities snapped / failed | Reachable origins | Reachable ACS weight (% of all) | Weighted path (km) | Weighted connector-inclusive (km) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| origin_250m_facility_fixed_500m | 250 m | 500 m | 23 / 3 | 41 / 0 | 23 | 405,338 (95.4%) | 4.218 | 4.368 |
| origin_500m_facility_fixed_500m | 500 m | 500 m | 24 / 2 | 41 / 0 | 24 | 412,504 (97.1%) | 4.426 | 4.580 |
| origin_1000m_facility_fixed_500m | 1000 m | 500 m | 26 / 0 | 41 / 0 | 26 | 424,963 (100.0%) | 4.813 | 4.982 |
| origin_2000m_facility_fixed_500m | 2000 m | 500 m | 26 / 0 | 41 / 0 | 26 | 424,963 (100.0%) | 4.813 | 4.982 |
| facility_250m_origin_fixed_1000m | 1000 m | 250 m | 26 / 0 | 41 / 0 | 26 | 424,963 (100.0%) | 4.813 | 4.982 |
| facility_500m_origin_fixed_1000m | 1000 m | 500 m | 26 / 0 | 41 / 0 | 26 | 424,963 (100.0%) | 4.813 | 4.982 |
| facility_1000m_origin_fixed_1000m | 1000 m | 1000 m | 26 / 0 | 41 / 0 | 26 | 424,963 (100.0%) | 4.813 | 4.982 |
| facility_2000m_origin_fixed_1000m | 1000 m | 2000 m | 26 / 0 | 41 / 0 | 26 | 424,963 (100.0%) | 4.813 | 4.982 |

A lower mean under a stricter snap threshold is not an improvement if difficult-to-snap origins and their population weights are excluded.

## Geographic and routing exceptions

| ZCTA | Finding |
|---|---|
| 43547 | Absolute network-minus-straight-line difference is 5.507 km; origin connector is 25.0 m. Separately, local polygon area is 0.675 of official and symmetric difference is 56.0%. The boundary mismatch does not itself explain the route difference. |
| 43620 | Straight-line denominator is 14.78 m; both points snap to the same edge location: True. The ratio is explicitly unstable and is not an interpretable standalone accessibility finding. |
| 43412 | Origin connector is 805.9 m and facility connector is 42.4 m; together 848.3 m. Road edge proximity is computed, but traversability of either straight connector to an entrance or through barriers is unverified. |

## Interpretation limits

The engine does not model travel time, speeds, service availability, appointment access, eligibility, affordability, facility capacity, utilization, or causality. Census ACS population estimates are complete-ZCTA totals with uncertainty not propagated. Nearest-edge snapping improves geometric attachment compared with nearest nodes, but straight connectors remain unverified. Network coverage validation checks stored graph extents and route connectivity; it cannot establish complete OSM road tagging or source completeness. No 2SFCA/E2SFCA is calculated.

## Diagnostic files

- `geography_comparison.geojson`: local and official 2020 ZCTA geometry overlays.
- `graph_coverage.geojson`: study polygon buffer, official county, and archived graph extent.
- `snaps_connectors_and_routes.geojson`: origins, facilities, edge snaps, connectors, and selected baseline routes.
- `zcta_distance_results.csv`: per-ZCTA distances and status by facility and threshold scenario.
- `geography_validation.csv`: per-ZCTA Gazetteer, county-overlap, and geometry comparison checks.

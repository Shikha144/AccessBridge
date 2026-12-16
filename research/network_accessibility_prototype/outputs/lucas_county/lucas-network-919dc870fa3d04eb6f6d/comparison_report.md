# Lucas County Network Accessibility Prototype

- **Run ID:** `lucas-network-919dc870fa3d04eb6f6d`
- **Generated (UTC):** `2026-12-15T17:17:26.649214Z`
- **Study area:** Lucas County, Ohio (FIPS 39095); 26 2020 Census ZCTAs
- **HRSA vintage:** New HRSA CSV retrieved 2026-12-15; not the November 11, 2026 snapshot
- **OSM graph:** `lucas-county-osm-drive-20261215`

## Summary

| Measure | Result |
|---|---:|
| ZCTA origins | 26 |
| Network-reachable origins | 26 |
| Origin snap failures | 0 |
| No route within cost cutoff | 0 |
| HRSA facilities | 41 |
| Facility snap failures | 0 |
| Facility location types (Permanent / Seasonal / Mobile) | 17 / 10 / 14 |
| Demand population estimate | 424,963 |
| Reachable demand population | 424,963 (100.00%) |
| Population-weighted network path distance | 4.680 km |
| Population-weighted network distance including snap connectors | 4.920 km |
| Population-weighted straight-line distance to same network-selected facility | 3.919 km |
| Network + snap / same-destination straight-line distance ratio | 1.255x |

Weighted distance summaries use reachable ZCTAs only; the separately reported reachable-population percentage uses all ZCTA population estimates.

## Origin-level comparison

The straight-line comparison in the final column uses the same destination selected by network routing. An independent straight-line-nearest facility is also included for context.

| ZCTA | Population | Network status | Network-selected facility | Network path (km) | Snap connectors (km) | Network + snaps (km) | Straight line to same facility (km) | Straight-line nearest (km) |
|---|---:|---|---|---:|---:|---:|---:|---:|
| 43412 | 4,109 | reachable | BPS-H80-014239 | 17.045 | 0.911 | 17.956 | 16.024 | 15.718 |
| 43434 | 106 | reachable | BPS-H80-033148 | 9.185 | 0.173 | 9.358 | 7.808 | 6.541 |
| 43504 | 1,086 | reachable | BPS-H80-017798 | 12.245 | 0.732 | 12.977 | 8.481 | 8.481 |
| 43528 | 16,702 | reachable | BPS-H80-017798 | 3.631 | 0.169 | 3.800 | 2.442 | 2.442 |
| 43537 | 29,639 | reachable | BPS-H80-040909 | 5.779 | 0.254 | 6.034 | 4.817 | 4.817 |
| 43542 | 4,485 | reachable | BPS-H80-017798 | 8.163 | 0.852 | 9.015 | 7.478 | 7.420 |
| 43547 | 616 | reachable | BPS-H80-017798 | 23.145 | 0.153 | 23.297 | 17.674 | 17.674 |
| 43560 | 32,950 | reachable | BPS-H80-041703 | 10.923 | 0.416 | 11.340 | 9.145 | 8.181 |
| 43566 | 8,350 | reachable | BPS-H80-017798 | 17.557 | 0.894 | 18.451 | 15.853 | 14.467 |
| 43571 | 7,166 | reachable | BPS-H80-017798 | 16.394 | 0.497 | 16.891 | 13.825 | 13.825 |
| 43604 | 9,708 | reachable | BPS-H80-034785 | 0.430 | 0.147 | 0.576 | 0.219 | 0.219 |
| 43605 | 24,432 | reachable | BPS-H80-027945 | 0.692 | 0.102 | 0.794 | 0.552 | 0.552 |
| 43606 | 24,630 | reachable | BPS-H80-034782 | 3.994 | 0.108 | 4.102 | 3.759 | 3.333 |
| 43607 | 19,969 | reachable | BPS-H80-042474 | 3.404 | 0.226 | 3.630 | 2.923 | 2.715 |
| 43608 | 14,158 | reachable | BPS-H80-033149 | 0.431 | 0.253 | 0.684 | 0.097 | 0.097 |
| 43609 | 20,495 | reachable | BPS-H80-000596 | 1.896 | 0.110 | 2.006 | 1.582 | 1.495 |
| 43610 | 4,057 | reachable | BPS-H80-027135 | 1.503 | 0.120 | 1.623 | 1.166 | 1.166 |
| 43611 | 18,863 | reachable | BPS-H80-040160 | 5.851 | 0.106 | 5.956 | 4.167 | 4.167 |
| 43612 | 28,231 | reachable | BPS-H80-036881 | 5.724 | 0.281 | 6.004 | 5.010 | 3.849 |
| 43613 | 30,597 | reachable | BPS-H80-034782 | 0.468 | 0.127 | 0.596 | 0.427 | 0.427 |
| 43614 | 29,396 | reachable | BPS-H80-034904 | 4.418 | 0.291 | 4.709 | 3.458 | 3.458 |
| 43615 | 40,813 | reachable | BPS-H80-027136 | 0.651 | 0.231 | 0.882 | 0.619 | 0.619 |
| 43616 | 20,420 | reachable | BPS-H80-027945 | 9.439 | 0.172 | 9.611 | 8.578 | 8.578 |
| 43617 | 8,586 | reachable | BPS-H80-027136 | 6.904 | 0.379 | 7.282 | 5.066 | 5.066 |
| 43620 | 5,039 | reachable | BPS-H80-030418 | 0.000 | 0.107 | 0.107 | 0.015 | 0.015 |
| 43623 | 20,360 | reachable | BPS-H80-041703 | 3.173 | 0.078 | 3.251 | 2.214 | 2.214 |

## Method and limitations

- Directed OSM motor-vehicle graph; route cost is shortest-path distance using OSM edge `length` in meters. This is not travel time.
- Origin and facility snapping use the configured maximum distances recorded in the machine-readable output. Failed facility snaps are audited independently from origin failures and network disconnection/cutoff.
- Network path distance runs between snapped nodes. The off-network origin/facility connectors are not included in the AccessX route itself; the report provides both route-only and connector-inclusive totals.
- Population weights use 2023 ACS 5-year B01003 total resident estimates at existing ZCTA internal points. Full-ZCTA counts are not county-clipped; ACS margins of error are retained but not propagated.
- Permanent, Seasonal, and Mobile locations remain separate in the HRSA provenance and facility snap audit. The data do not establish that a listed facility is open at the travel date.
- No 2SFCA/E2SFCA measure was calculated because facility capacity and demand definitions are not validated.
- OSM attribution: © OpenStreetMap contributors, ODbL 1.0.

## Decisions for research review

- Confirm the origin/facility snap tolerances and the 100 km network-cost cutoff.
- Confirm whether and how seasonal/mobile sites should be interpreted for specific travel dates or service schedules.
- Confirm whether complete-ZCTA population weights are acceptable or whether county-clipped demand is required.
- Confirm whether driving distance is the appropriate first transport mode; no transit or travel-time claim is made.

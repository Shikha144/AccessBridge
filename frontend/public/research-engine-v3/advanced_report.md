# Lucas County network accessibility Engine v3.0.0

- **Run ID:** `lucas-engine-v3.0.0-8442eab708d441ebbc11`
- **Generated UTC:** `2026-12-15T19:34:50.357332Z`
- **Input graph:** `lucas-county-osm-drive-20261215`
- **ZCTAs:** 26 complete units
- **ACS B01003 sum:** 424,963; not Lucas County population

## Implemented measures

- Directed network path distance to every eligible facility record on the archived drive graph.
- Cumulative facility-record opportunities within 2.5, 5, and 10 km of directed network path.
- Hansen-style count-based potential access using exponential distance-decay scales of 2.5, 5, and 10 km.
- Population-weighted summaries use complete-ZCTA ACS B01003 counts. The ZCTAs are demand-point proxies.
- Zero-opportunity counts flag distance-based gaps at stated cutoffs; they are not an underserved-area determination.

Facility records are individual opportunities, not capacity. Mobile and Seasonal classification does not establish a service date or availability. Network path distance excludes the straight-line origin/facility snap connectors; these connectors remain unverified.

## Scenario summaries

| Facility scenario | Sites | Weighted sites within 2.5 km | Within 5 km | Within 10 km | Hansen count potential (5 km scale) |
|---|---:|---:|---:|---:|---:|
| Permanent + Seasonal + Mobile | 41 | 2.281 | 4.405 | 16.351 | 6.672 |
| Permanent + Seasonal | 27 | 1.061 | 3.039 | 10.616 | 4.419 |
| Permanent only | 17 | 0.638 | 1.970 | 6.710 | 2.795 |

## Unsupported measures and data limits

- **walking_network:** No walking-specific graph is archived; the motor-vehicle graph omits pedestrian paths.
- **cycling_network:** No cycling-specific graph is archived; the motor-vehicle graph does not encode bicycle access rules.
- **travel_time:** The archived graph contains only partial maxspeed tags and no validated edge travel-time profile; posted limits are not treated as actual travel speeds.
- **facility_capacity_adjusted_models:** HRSA service-site records have no validated service-specific capacity field. A site count is not capacity; generic 2SFCA/E2SFCA kernels require explicit capacity inputs.
- **service_specific_population_demand:** The validated demand input is complete-ZCTA total population (ACS B01003), not service-specific demand or population allocated to within-ZCTA locations.
- **Travel-time isochrones:** not produced. No complete, validated edge travel-time profile is archived; posted speed limits are not treated as actual travel speeds.
- **Walking/cycling:** not produced. A motor-vehicle graph is not substituted for mode-specific networks.
- **2SFCA/E2SFCA:** executable mathematical kernels are included, but not applied to Lucas County. Current HRSA records do not supply defensible capacity, and current ACS B01003 is not service-specific demand. Use of facility record count as capacity is prohibited.
- **Underserved classification:** not produced. A distance-based gap at an exploratory cutoff is not a validated healthcare-underservice threshold.
- **CDC PLACES:** retained as separate Phase 2 context; modeled prevalence is not a count of healthcare demand.
- Network-derived distances do not establish realized access, travel time, appointment access, affordability, facility capacity, utilization, or service availability.

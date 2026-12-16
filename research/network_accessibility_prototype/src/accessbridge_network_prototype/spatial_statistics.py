from __future__ import annotations

import hashlib
import json
import math
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import geopandas as gpd
import numpy as np
from esda import G_Local, Moran, Moran_Local
from libpysal.weights import Queen
from scipy.stats import spearmanr
from shapely.geometry import shape
from spreg import ML_Error, ML_Lag, OLS

from accessbridge_network_prototype.analysis import (
    canonical_json_bytes,
    default_output_dir,
    prototype_root,
    repository_root,
    sha256_file,
)


PERMUTATIONS = 999
RANDOM_SEED = 20261215
ENGINE_V3_RUN_ID = "lucas-engine-v3.0.0-8442eab708d441ebbc11"
RESULT_FIELDS = {
    "diabetes_pct": "CDC PLACES modeled crude adult diabetes prevalence (%)",
    "high_blood_pressure_pct": "CDC PLACES modeled crude adult high blood pressure prevalence (%)",
    "depression_pct": "CDC PLACES modeled crude adult depression prevalence (%)",
    "foodinsecu_pct": "CDC PLACES modeled adult food insecurity prevalence (%)",
    "poverty_rate_pct": "ACS population below poverty level (%)",
    "median_household_income_usd": "ACS median household income estimate (2023 USD)",
    "no_vehicle_household_rate_pct": "ACS occupied households with no vehicle (%)",
    "network_facility_opportunities_5km": "Engine v3 count of HRSA site records within 5 km driving-network path distance",
    "network_hansen_count_potential_5km": "Engine v3 count-based exponential-decay potential, 5 km decay scale",
}


class SpatialStatisticsInputError(ValueError):
    """Raised when validated research indicators or geographies are inconsistent."""


def weighted_gini(values: Sequence[float], weights: Sequence[float]) -> float | None:
    """Population-weighted Gini across area-level accessibility values."""
    data = np.asarray(values, dtype=float)
    population = np.asarray(weights, dtype=float)
    if data.ndim != 1 or population.ndim != 1 or data.size != population.size or data.size == 0:
        raise ValueError("Gini values and weights must be non-empty one-dimensional arrays of equal size")
    if not np.isfinite(data).all() or not np.isfinite(population).all():
        raise ValueError("Gini values and weights must be finite")
    if (data < 0).any() or (population < 0).any() or population.sum() <= 0:
        raise ValueError("Gini values and weights must be non-negative with positive total population")
    mean = float(np.average(data, weights=population))
    if mean == 0:
        return None
    pairwise_difference = np.abs(data[:, None] - data[None, :])
    weighted_difference = population[:, None] * population[None, :] * pairwise_difference
    return float(weighted_difference.sum() / (2 * population.sum() ** 2 * mean))


def lorenz_curve(values: Sequence[float], weights: Sequence[float]) -> dict[str, Any]:
    """Return population-share and cumulative accessibility-share coordinates."""
    data = np.asarray(values, dtype=float)
    population = np.asarray(weights, dtype=float)
    if data.ndim != 1 or population.ndim != 1 or data.size != population.size or data.size == 0:
        raise ValueError("Lorenz values and weights must be non-empty arrays of equal size")
    if not np.isfinite(data).all() or not np.isfinite(population).all():
        raise ValueError("Lorenz values and weights must be finite")
    if (data < 0).any() or (population < 0).any() or population.sum() <= 0:
        raise ValueError("Lorenz values and weights must be non-negative with positive total population")
    order = np.argsort(data, kind="stable")
    ordered_population = population[order]
    ordered_access = data[order] * ordered_population
    total_access = float(ordered_access.sum())
    cumulative_population = np.concatenate(([0.0], np.cumsum(ordered_population) / population.sum()))
    if total_access == 0:
        cumulative_access = np.zeros(data.size + 1, dtype=float)
    else:
        cumulative_access = np.concatenate(([0.0], np.cumsum(ordered_access) / total_access))
    return {
        "population_share": cumulative_population.tolist(),
        "cumulative_access_opportunity_share": cumulative_access.tolist(),
        "total_population_weighted_access_opportunities": total_access,
        "interpretation": (
            "Area-level opportunity counts weighted by complete-ZCTA ACS population; "
            "not a person-level distribution of realized healthcare access."
        ),
    }


def _validated_weights(geometries: gpd.GeoDataFrame, id_column: str = "zcta5"):
    ids = geometries[id_column].astype(str).tolist()
    if len(ids) != len(set(ids)) or any(not item.isdigit() or len(item) != 5 for item in ids):
        raise SpatialStatisticsInputError("Study geometries require unique five-digit ZCTA IDs")
    weights = Queen.from_dataframe(geometries, ids=ids, use_index=False)
    centroids = geometries.geometry.centroid
    coordinate_by_id = dict(zip(ids, zip(centroids.x, centroids.y)))
    islands = list(weights.islands)
    for island in islands:
        nearest = min(
            (other for other in ids if other != island),
            key=lambda other: (
                (coordinate_by_id[island][0] - coordinate_by_id[other][0]) ** 2
                + (coordinate_by_id[island][1] - coordinate_by_id[other][1]) ** 2
            ),
        )
        weights.neighbors[island] = [nearest]
        weights.weights[island] = [1.0]
        if island not in weights.neighbors[nearest]:
            weights.neighbors[nearest].append(island)
            weights.weights[nearest].append(1.0)
    weights.transform = "R"
    return weights, islands


def _association(values: Sequence[float], weights, permutations: int, seed: int) -> dict[str, Any]:
    data = np.asarray(values, dtype=float)
    if data.size < 4 or not np.isfinite(data).all():
        raise SpatialStatisticsInputError("Spatial statistics require at least four finite observations")
    if np.ptp(data) == 0:
        raise SpatialStatisticsInputError("Spatial statistics cannot be calculated for a constant indicator")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        global_moran = Moran(data, weights, permutations=permutations, two_tailed=True)
        local_moran = Moran_Local(
            data, weights, permutations=permutations, n_jobs=1, seed=seed, keep_simulations=False
        )
        local_gi = G_Local(
            data,
            weights,
            transform="B",
            permutations=permutations,
            star=True,
            n_jobs=1,
            seed=seed,
            keep_simulations=False,
        )
    cluster_names = {1: "high-high", 2: "low-high", 3: "low-low", 4: "high-low"}
    local = [
        {
            "local_moran_i": float(local_moran.Is[index]),
            "local_moran_z_score": (
                float((local_moran.Is[index] - local_moran.EIc[index]) / math.sqrt(local_moran.VIc[index]))
                if local_moran.VIc[index] > 0
                else None
            ),
            "permutation_p": float(local_moran.p_sim[index]),
            "quadrant": int(local_moran.q[index]),
            "cluster": (
                cluster_names[int(local_moran.q[index])]
                if local_moran.p_sim[index] <= 0.05
                else "not_significant_at_0.05"
            ),
            "gi_star_z_score": (
                float(local_gi.Zs[index]) if math.isfinite(float(local_gi.Zs[index])) else None
            ),
            "gi_star_permutation_p": float(local_gi.p_sim[index]),
            "gi_star_cluster": (
                "hot_spot"
                if math.isfinite(float(local_gi.Zs[index]))
                and local_gi.Zs[index] > 0
                and local_gi.p_sim[index] <= 0.05
                else "cold_spot"
                if math.isfinite(float(local_gi.Zs[index]))
                and local_gi.Zs[index] < 0
                and local_gi.p_sim[index] <= 0.05
                else "not_significant_at_0.05"
            ),
        }
        for index in range(data.size)
    ]
    return {
        "global_moran_i": float(global_moran.I),
        "global_moran_expected_i": float(global_moran.EI),
        "global_moran_z_score": float(global_moran.z_sim),
        "global_moran_permutation_p": float(global_moran.p_sim),
        "local_results": local,
    }


def _spatial_regression(
    rows: Sequence[Mapping[str, Any]],
    weights,
    outcome: str = "diabetes_pct",
    predictors: Sequence[str] = ("poverty_rate_pct", "network_facility_opportunities_5km"),
) -> dict[str, Any]:
    matrix = np.asarray([[float(row[name]) for name in predictors] for row in rows], dtype=float)
    response = np.asarray([[float(row[outcome])] for row in rows], dtype=float)
    if matrix.shape[0] < 20:
        return {
            "status": "not_fitted",
            "reason": "At least 20 complete area observations are required for these exploratory spatial models.",
        }
    if np.any(np.std(matrix, axis=0) == 0) or np.std(response) == 0:
        return {"status": "not_fitted", "reason": "Outcome or predictor is constant in the validated study data."}
    means = matrix.mean(axis=0)
    scales = matrix.std(axis=0)
    standardized = (matrix - means) / scales
    names = ["poverty_rate_pct (1 SD)", "facility_opportunities_5km (1 SD)"]

    def summary(model) -> dict[str, Any]:
        coefficient_names = list(getattr(model, "name_x", []))
        betas = np.asarray(model.betas).reshape(-1)
        errors = np.asarray(getattr(model, "std_err", [])).reshape(-1)
        z_stats = getattr(model, "z_stat", [])
        terms = []
        for index, coefficient in enumerate(betas):
            terms.append(
                {
                    "term": coefficient_names[index] if index < len(coefficient_names) else f"term_{index}",
                    "estimate": float(coefficient),
                    "standard_error": float(errors[index]) if index < len(errors) else None,
                    "z_or_t_statistic": float(z_stats[index][0]) if index < len(z_stats) else None,
                    "p_value": float(z_stats[index][1]) if index < len(z_stats) else None,
                }
            )
        return {
            "terms": terms,
            "r_squared_or_pseudo_r_squared": float(
                getattr(model, "pr2", getattr(model, "r2", float("nan")))
            ),
            "n": int(response.shape[0]),
        }

    ols = OLS(
        response,
        standardized,
        w=weights,
        spat_diag=True,
        moran=True,
        name_y=outcome,
        name_x=names,
        name_w="queen_contiguity",
        name_ds="Lucas County 2020 ZCTA cross-section",
    )
    lag = ML_Lag(
        response,
        standardized,
        w=weights,
        method="full",
        spat_diag=False,
        name_y=outcome,
        name_x=names,
        name_w="queen_contiguity",
    )
    error = ML_Error(
        response,
        standardized,
        w=weights,
        method="full",
        name_y=outcome,
        name_x=names,
        name_w="queen_contiguity",
    )
    return {
        "status": "exploratory_ecological_cross_section",
        "outcome": outcome,
        "predictors_standardized": list(predictors),
        "sample_size": int(response.shape[0]),
        "ols": summary(ols),
        "ols_residual_moran_i": (
            float(ols.moran_res[0]) if hasattr(ols, "moran_res") else None
        ),
        "spatial_lag": summary(lag),
        "spatial_error": summary(error),
        "interpretation": (
            "Exploratory area-level association only. The cross-sectional 26-ZCTA study is small, "
            "ecological, and non-causal; estimates are not individual health risks or policy effects."
        ),
    }


def analyze_spatial_indicators(
    rows: Sequence[Mapping[str, Any]],
    geometries: gpd.GeoDataFrame,
    permutations: int = PERMUTATIONS,
    seed: int = RANDOM_SEED,
) -> dict[str, Any]:
    if len(rows) != len(geometries) or len(rows) < 4:
        raise SpatialStatisticsInputError("Indicator rows and geometries must cover the same study areas")
    by_id: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        identifier = str(row.get("zcta5", ""))
        if not identifier or identifier in by_id:
            raise SpatialStatisticsInputError("Indicator rows require unique ZCTA identifiers")
        by_id[identifier] = row
    ids = geometries["zcta5"].astype(str).tolist()
    if set(ids) != set(by_id):
        raise SpatialStatisticsInputError("Indicator ZCTA identifiers do not match the study geometries")
    ordered_rows = [by_id[identifier] for identifier in ids]
    weights, repaired_islands = _validated_weights(geometries)

    associations: dict[str, Any] = {}
    indicator_ids: dict[str, list[str]] = {}
    for indicator, description in RESULT_FIELDS.items():
        values = [row.get(indicator) for row in ordered_rows]
        complete_indices = [index for index, value in enumerate(values) if value is not None]
        if len(complete_indices) < 4:
            associations[indicator] = {
                "status": "insufficient_complete_values",
                "available_count": len(complete_indices),
                "description": description,
            }
            continue
        numeric = [float(values[index]) for index in complete_indices]
        if not all(math.isfinite(value) for value in numeric):
            raise SpatialStatisticsInputError(f"Indicator {indicator} contains non-finite values")
        try:
            subset_geometry = geometries.iloc[complete_indices].copy()
            subset_weights, _ = _validated_weights(subset_geometry)
            result = _association(numeric, subset_weights, permutations, seed)
        except SpatialStatisticsInputError as exc:
            associations[indicator] = {"status": "not_estimable", "reason": str(exc)}
            continue
        result["status"] = "estimated_exploratory"
        result["description"] = description
        result["available_count"] = len(complete_indices)
        result["missing_zctas"] = [
            ids[index] for index, value in enumerate(values) if value is None
        ]
        indicator_ids[indicator] = [ids[index] for index in complete_indices]
        result["permutations"] = permutations
        result["weights"] = "Queen contiguity, row-standardized"
        result["gi_star_weights"] = "Queen contiguity, binary weights; Getis-Ord Gi* includes self (star=true)"
        result["multiple_testing_note"] = (
            "Local permutation p-values are unadjusted across locations and indicators; "
            "treat local clusters as exploratory."
        )
        associations[indicator] = result

    access_values = [float(row["network_facility_opportunities_5km"]) for row in ordered_rows]
    population = [float(row["population_estimate_complete_zcta"]) for row in ordered_rows]
    gini = weighted_gini(access_values, population)
    lorenz = lorenz_curve(access_values, population)
    poverty_order = sorted(
        range(len(ordered_rows)),
        key=lambda index: (float(ordered_rows[index]["poverty_rate_pct"]), ids[index]),
    )
    group_size = max(1, math.ceil(len(poverty_order) * 0.25))
    low_indices = poverty_order[:group_size]
    high_indices = poverty_order[-group_size:]

    def weighted_access(indices: Sequence[int]) -> float:
        denominator = sum(population[index] for index in indices)
        if denominator <= 0:
            raise SpatialStatisticsInputError("A poverty comparison group has no positive population weight")
        return sum(access_values[index] * population[index] for index in indices) / denominator

    low_access = weighted_access(low_indices)
    high_access = weighted_access(high_indices)
    disparity = {
        "group_definition": (
            f"Lowest and highest poverty-rate quartiles by ZCTA; {group_size} ZCTAs per group. "
            "Population-weighted complete-ZCTA estimates are used."
        ),
        "low_poverty_zctas": [ids[index] for index in low_indices],
        "high_poverty_zctas": [ids[index] for index in high_indices],
        "population_weighted_facility_opportunities_within_5km": {
            "lowest_poverty_quartile": low_access,
            "highest_poverty_quartile": high_access,
            "high_minus_low": high_access - low_access,
        },
        "interpretation": (
            "Ecological comparison of area-level poverty and driving-network opportunity. "
            "This does not identify individual socioeconomic status or establish causal inequity."
        ),
    }
    relationships = {}
    for label, x_name, y_name in (
        ("diabetes_and_poverty", "diabetes_pct", "poverty_rate_pct"),
        ("diabetes_and_network_opportunities", "diabetes_pct", "network_facility_opportunities_5km"),
        ("food_insecurity_and_poverty", "foodinsecu_pct", "poverty_rate_pct"),
    ):
        pairs = [
            (float(row[x_name]), float(row[y_name]))
            for row in ordered_rows
            if row.get(x_name) is not None and row.get(y_name) is not None
        ]
        x_values = [pair[0] for pair in pairs]
        y_values = [pair[1] for pair in pairs]
        if len(pairs) < 3 or len(set(x_values)) < 2 or len(set(y_values)) < 2:
            relationships[label] = {
                "status": "not_estimable",
                "x_indicator": x_name,
                "y_indicator": y_name,
                "n": len(pairs),
                "spearman_rho": None,
                "two_sided_p_value": None,
            }
        else:
            coefficient, p_value = spearmanr(x_values, y_values)
            relationships[label] = {
                "status": "estimated_exploratory",
                "x_indicator": x_name,
                "y_indicator": y_name,
                "n": len(pairs),
                "spearman_rho": float(coefficient),
                "two_sided_p_value": float(p_value),
                "interpretation": "Descriptive ecological association; no causal or individual-level interpretation.",
            }
    regression = _spatial_regression(ordered_rows, weights)
    local_rows = {}
    for indicator, result in associations.items():
        if result.get("status") != "estimated_exploratory":
            continue
        valid_ids = indicator_ids[indicator]
        for identifier, local in zip(valid_ids, result["local_results"]):
            local_rows.setdefault(identifier, {})[indicator] = local
    for index, identifier in enumerate(ids):
        local_rows.setdefault(identifier, {})["population_estimate_complete_zcta"] = int(population[index])
        local_rows[identifier]["poverty_rate_pct"] = float(ordered_rows[index]["poverty_rate_pct"])
        local_rows[identifier]["network_facility_opportunities_5km"] = access_values[index]
    return {
        "n_zctas": len(ids),
        "permutations": permutations,
        "random_seed": seed,
        "spatial_weights": {
            "definition": "Queen polygon contiguity; row-standardized.",
            "island_repair": "An isolated polygon, if present, is symmetrically linked to its nearest centroid neighbor.",
            "repaired_islands": repaired_islands,
            "island_count": len(repaired_islands),
            "connected_component_count": len(set(weights.component_labels)),
        },
        "indicator_associations": associations,
        "equity": {
            "gini_coefficient_facility_opportunities_5km": gini,
            "lorenz_curve_facility_opportunities_5km": lorenz,
            "access_by_poverty_quartile": disparity,
            "accessibility_gini_interpretation": (
                "Population-weighted Gini across area-level counts of facility records within 5 km. "
                "It is not a person-level or capacity-adjusted healthcare-access inequality measure."
            ),
        },
        "area_level_health_equity_relationships": relationships,
        "spatial_regression": regression,
        "zcta_results": local_rows,
        "limitations": [
            "26 assigned ZCTAs are the analytical units; area-level associations cannot be interpreted as individual-level effects.",
            "CDC PLACES estimates are modeled area-level prevalence, not individual diagnoses or observed service use.",
            "Engine v3 accessibility is facility-record count and complete-ZCTA population weighting, not provider capacity or realized access.",
            "The local study polygons are the existing approved research geometry; some differ from official Census boundaries.",
            "Local Moran and Gi* p-values are unadjusted for multiple comparisons and should not be used as confirmatory findings.",
            "Queen contiguity is a sensitivity-dependent spatial-weights choice; findings may change under alternate weights.",
        ],
    }


def load_spatial_inputs() -> tuple[list[dict[str, Any]], gpd.GeoDataFrame, dict[str, str]]:
    root = repository_root()
    public = root / "frontend" / "public" / "ohio-research"
    geometry_path = public / "study_areas.geojson"
    phase2_manifest_path = public / "manifest.json"
    # The published polygon bundle includes the validated Phase 2 values as feature properties.
    metrics_path = public / "study_areas.geojson"
    engine_path = (
        prototype_root()
        / "outputs"
        / "lucas_county"
        / "engine_v3"
        / ENGINE_V3_RUN_ID
        / "advanced_results.json"
    )
    provenance_path = engine_path.with_name("provenance_manifest.json")
    try:
        geojson = json.loads(geometry_path.read_text(encoding="utf-8"))
        phase2_manifest = json.loads(phase2_manifest_path.read_text(encoding="utf-8"))
        engine = json.loads(engine_path.read_text(encoding="utf-8"))
        provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SpatialStatisticsInputError(f"Unable to load validated research inputs: {exc}") from exc
    if geojson.get("type") != "FeatureCollection" or not isinstance(geojson.get("features"), list):
        raise SpatialStatisticsInputError("Published research geometry is not a valid FeatureCollection")
    if (
        phase2_manifest.get("study", {}).get("county_fips") != "39095"
        or phase2_manifest.get("row_count") != 26
    ):
        raise SpatialStatisticsInputError("Published Phase 2 manifest does not describe the 26-ZCTA study")
    if engine.get("run_id") != ENGINE_V3_RUN_ID or provenance.get("run_id") != ENGINE_V3_RUN_ID:
        raise SpatialStatisticsInputError("Engine v3 run identity does not match the reviewed analysis")
    expected_hash = provenance.get("output_checksums", {}).get("advanced_results.json", {}).get("sha256")
    if sha256_file(engine_path) != expected_hash:
        raise SpatialStatisticsInputError("Engine v3 results checksum does not match its provenance")
    features = []
    seen = set()
    for feature in geojson["features"]:
        properties = feature.get("properties", {})
        identifier = str(properties.get("zcta5", ""))
        if properties.get("county_fips") != "39095":
            continue
        if not identifier.isdigit() or len(identifier) != 5 or identifier in seen:
            raise SpatialStatisticsInputError(f"Invalid or duplicate study ZCTA identifier {identifier!r}")
        if not feature.get("geometry"):
            raise SpatialStatisticsInputError(f"Missing geometry for ZCTA {identifier}")
        seen.add(identifier)
        features.append(
            {
                **properties,
                "zcta5": identifier,
                "geometry": shape(feature["geometry"]),
            }
        )
    all_results = engine["facility_scenarios"]["all_classes"]["origin_results"]
    result_by_id = {row["zcta5"]: row for row in all_results}
    if len(features) != 26 or set(result_by_id) != seen:
        raise SpatialStatisticsInputError("Phase 2 and Engine v3 must match all 26 unique study ZCTAs")
    rows = []
    for feature in features:
        access = result_by_id[feature["zcta5"]]
        row = {
            key: feature.get(key)
            for key in RESULT_FIELDS
            if key not in {"network_facility_opportunities_5km", "network_hansen_count_potential_5km"}
        }
        row.update(
            {
                "zcta5": feature["zcta5"],
                "population_estimate_complete_zcta": access["population_estimate_complete_zcta"],
                "network_facility_opportunities_5km": access[
                    "cumulative_facility_opportunities_within_m"
                ]["5000"],
                "network_hansen_count_potential_5km": access[
                    "hansen_count_potential_by_decay_scale_m"
                ]["5000"],
            }
        )
        required_fields = {
            "diabetes_pct",
            "poverty_rate_pct",
            "network_facility_opportunities_5km",
            "network_hansen_count_potential_5km",
        }
        if any(row[key] is None for key in required_fields):
            raise SpatialStatisticsInputError(
                f"Required validated indicator is missing for ZCTA {feature['zcta5']}"
            )
        rows.append(row)
    frame = gpd.GeoDataFrame(features, geometry="geometry", crs="EPSG:4326").to_crs("EPSG:26917")
    checksums = {
        "phase2_study_geometry_and_indicators_sha256": sha256_file(metrics_path),
        "phase2_manifest_sha256": sha256_file(phase2_manifest_path),
        "engine_v3_results_sha256": sha256_file(engine_path),
        "engine_v3_provenance_sha256": sha256_file(provenance_path),
        "method_code_sha256": sha256_file(Path(__file__)),
        "dependency_lock_sha256": sha256_file(prototype_root() / "uv.lock"),
    }
    return rows, frame, checksums


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def run_spatial_statistics(
    output_root: Path | None = None,
    permutations: int = PERMUTATIONS,
    seed: int = RANDOM_SEED,
) -> tuple[dict[str, Any], Path]:
    if not isinstance(permutations, int) or permutations < 99:
        raise ValueError("Use at least 99 permutations for the exploratory spatial analysis")
    rows, geometries, checksums = load_spatial_inputs()
    settings = {
        "permutations": permutations,
        "random_seed": seed,
        "spatial_weights": "Queen contiguity with nearest-neighbor repair for islands",
        "local_significance_alpha": 0.05,
        "engine_v3_run_id": ENGINE_V3_RUN_ID,
    }
    run_hash = hashlib.sha256(canonical_json_bytes({"settings": settings, "inputs": checksums})).hexdigest()[:20]
    run_id = f"lucas-spatial-statistics-v1.0.0-{run_hash}"
    result = analyze_spatial_indicators(rows, geometries, permutations=permutations, seed=seed)
    result.update(
        {
            "schema_version": 1,
            "module_version": "1.0.0",
            "run_id": run_id,
            "generated_utc": _utc_now(),
            "study_area": {
                "name": "Lucas County, Ohio",
                "county_fips": "39095",
                "zcta_count": 26,
                "population_estimate_sum_complete_zctas": int(
                    sum(row["population_estimate_complete_zcta"] for row in rows)
                ),
                "population_interpretation": "Complete-ZCTA ACS sum, not Lucas County population.",
            },
            "source_vintages": {
                "geometry": "2020 Census ZCTAs represented by existing Lucas County research polygons",
                "acs": "2023 ACS 5-year (2019-2023)",
                "cdc_places": "2025 release, 2023 BRFSS modeled estimates",
                "network_accessibility": ENGINE_V3_RUN_ID,
            },
            "method_settings": settings,
            "source_checksums": checksums,
        }
    )
    output_root = output_root or (default_output_dir() / "spatial_statistics")
    output_dir = Path(output_root) / run_id
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite spatial statistics run {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=False)
    result_bytes = json.dumps(result, indent=2, allow_nan=False).encode("utf-8") + b"\n"
    _write_report(result, output_dir / "spatial_statistics_report.md")
    results_path = output_dir / "spatial_statistics.json"
    results_path.write_bytes(result_bytes)
    manifest = {
        "run_id": run_id,
        "input_checksums": checksums,
        "output_checksums": {
            "spatial_statistics.json": hashlib.sha256(result_bytes).hexdigest(),
            "spatial_statistics_report.md": sha256_file(output_dir / "spatial_statistics_report.md"),
        },
        "engine_v2_outputs_modified": False,
        "engine_v3_outputs_modified": False,
        "phase2_outputs_modified": False,
    }
    (output_dir / "provenance_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return result, output_dir


def _write_report(result: Mapping[str, Any], path: Path) -> None:
    equity = result["equity"]
    lines = [
        "# Lucas County spatial statistics and health equity",
        "",
        f"- **Run ID:** `{result['run_id']}`",
        f"- **Generated UTC:** `{result['generated_utc']}`",
        f"- **Study units:** {result['n_zctas']} ZCTAs; {result['study_area']['population_estimate_sum_complete_zctas']:,} complete-ZCTA ACS population estimate (not county population)",
        f"- **Permutations:** {result['permutations']:,}; seed {result['random_seed']}",
        "",
        "## Global spatial autocorrelation",
        "",
        "| Indicator | Moran's I | Permutation p |",
        "|---|---:|---:|",
    ]
    for name, value in result["indicator_associations"].items():
        if value.get("status") == "estimated_exploratory":
            lines.append(
                f"| {name} | {value['global_moran_i']:.4f} | {value['global_moran_permutation_p']:.4f} |"
            )
        else:
            lines.append(f"| {name} | Not estimable | {value.get('reason', value.get('status'))} |")
    lines.extend(
        [
            "",
            "## Accessibility inequality",
            "",
            f"- Population-weighted Gini across ZCTA site-record opportunity counts within 5 km: "
            f"{'not estimable' if equity['gini_coefficient_facility_opportunities_5km'] is None else f'{equity['gini_coefficient_facility_opportunities_5km']:.4f}'}",
            "- Lorenz coordinates are included in the machine-readable output.",
            "- The Gini is area-level accessibility opportunity, not person-level realized healthcare access or provider capacity.",
            "",
            "## Poverty-stratified area comparison",
            "",
            f"- Lowest poverty quartile: {equity['access_by_poverty_quartile']['population_weighted_facility_opportunities_within_5km']['lowest_poverty_quartile']:.3f} site records per population-weighted ZCTA.",
            f"- Highest poverty quartile: {equity['access_by_poverty_quartile']['population_weighted_facility_opportunities_within_5km']['highest_poverty_quartile']:.3f}.",
            f"- Difference (highest minus lowest): {equity['access_by_poverty_quartile']['population_weighted_facility_opportunities_within_5km']['high_minus_low']:.3f}.",
            f"- {equity['access_by_poverty_quartile']['interpretation']}",
            "",
            "## Area-level health-equity associations",
            "",
            "| Indicator pair | Spearman rho | Two-sided p | n |",
            "|---|---:|---:|---:|",
        ]
    )
    for label, association in result["area_level_health_equity_relationships"].items():
        rho = association["spearman_rho"]
        p_value = association["two_sided_p_value"]
        lines.append(
            f"| {label.replace('_', ' ')} | "
            f"{'Not available' if rho is None else f'{rho:.4f}'} | "
            f"{'Not available' if p_value is None else f'{p_value:.4g}'} | {association['n']} |"
        )
    lines.extend(
        [
            "",
            "## Spatial regression",
            "",
        ]
    )
    regression = result["spatial_regression"]
    lines.append(
        regression["interpretation"] if regression["status"] != "not_fitted" else regression["reason"]
    )
    if regression["status"] != "not_fitted":
        lines.extend(
            [
                "",
                "Coefficients for standardized predictors are ecological differences in diabetes prevalence percentage points per one standard deviation of the predictor. These models are presented side by side, not selected as a causal or policy model.",
                "",
                "| Model | Term | Estimate | Standard error | Nominal p | R² / pseudo-R² | n |",
                "|---|---|---:|---:|---:|---:|---:|",
            ]
        )
        for model_name in ("ols", "spatial_lag", "spatial_error"):
            model = regression[model_name]
            for term in model["terms"]:
                p_value = term.get("p_value")
                lines.append(
                    f"| {model_name} | {term['term']} | {term['estimate']:.4f} | "
                    f"{'Not available' if term.get('standard_error') is None else f'{term['standard_error']:.4f}'} | "
                    f"{'Not reported' if p_value is None else f'{p_value:.4g}'} | "
                    f"{model['r_squared_or_pseudo_r_squared']:.4f} | {model['n']} |"
                )
        lines.extend(
            [
                "",
                f"OLS residual Moran's I: {'Not available' if regression.get('ols_residual_moran_i') is None else f'{regression['ols_residual_moran_i']:.4f}'}.",
                "Spatial-model p-values are nominal and sensitive to the small sample, model assumptions, and Queen-contiguity weights; they are not corrected for the many indicators and specifications examined.",
            ]
        )
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {item}" for item in result["limitations"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_once(path: Path, payload: bytes) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite output {path}")
    path.write_bytes(payload)

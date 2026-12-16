from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import box

from accessbridge_network_prototype.spatial_statistics import (
    RESULT_FIELDS,
    analyze_spatial_indicators,
    load_spatial_inputs,
    lorenz_curve,
    run_spatial_statistics,
    weighted_gini,
)


def test_weighted_gini_and_lorenz_are_hand_checkable():
    assert weighted_gini([0, 10], [1, 1]) == pytest.approx(0.5)
    curve = lorenz_curve([0, 10], [1, 1])
    assert curve["population_share"] == pytest.approx([0, 0.5, 1])
    assert curve["cumulative_access_opportunity_share"] == pytest.approx([0, 0, 1])
    assert weighted_gini([0, 0], [1, 3]) is None


def test_spatial_indicators_calculate_global_local_and_gistar_results():
    rows = []
    features = []
    for index in range(4):
        identifier = f"0000{index + 1}"
        row = {
            "zcta5": identifier,
            "population_estimate_complete_zcta": 100 + index * 10,
            "network_facility_opportunities_5km": float(index + 1),
            "network_hansen_count_potential_5km": float(index + 2),
            "poverty_rate_pct": float(index * 2 + 1),
        }
        for field in RESULT_FIELDS:
            row.setdefault(field, float(index + 1))
        rows.append(row)
        features.append({"zcta5": identifier, "geometry": box(index % 2, index // 2, index % 2 + 1, index // 2 + 1)})
    geometries = gpd.GeoDataFrame(features, geometry="geometry", crs="EPSG:26917")

    result = analyze_spatial_indicators(rows, geometries, permutations=99, seed=7)

    diabetes = result["indicator_associations"]["diabetes_pct"]
    assert diabetes["status"] == "estimated_exploratory"
    assert isinstance(diabetes["global_moran_i"], float)
    assert len(diabetes["local_results"]) == 4
    assert "gi_star_z_score" in diabetes["local_results"][0]
    assert result["spatial_regression"]["status"] == "not_fitted"
    assert len(result["equity"]["lorenz_curve_facility_opportunities_5km"]["population_share"]) == 5


def test_real_phase2_and_engine_v3_inputs_are_joined_and_run_is_reproducible(tmp_path):
    rows, geometries, checksums = load_spatial_inputs()
    assert len(rows) == geometries.shape[0] == 26
    assert len({row["zcta5"] for row in rows}) == 26
    assert checksums["engine_v3_results_sha256"]
    result, output_dir = run_spatial_statistics(output_root=tmp_path, permutations=99)

    assert result["n_zctas"] == 26
    assert result["spatial_regression"]["status"] == "exploratory_ecological_cross_section"
    assert result["indicator_associations"]["diabetes_pct"]["status"] == "estimated_exploratory"
    assert result["equity"]["gini_coefficient_facility_opportunities_5km"] is not None
    assert (output_dir / "spatial_statistics.json").is_file()
    assert (output_dir / "provenance_manifest.json").is_file()
    report = (output_dir / "spatial_statistics_report.md").read_text(encoding="utf-8")
    assert "Area-level health-equity associations" in report
    assert "| spatial_lag |" in report
    assert "| spatial_error |" in report

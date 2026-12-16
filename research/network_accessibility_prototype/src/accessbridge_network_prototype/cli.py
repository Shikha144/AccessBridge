from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from accessbridge_network_prototype.analysis import (
    analyze_locations,
    build_network_archive,
    default_input_dir,
    default_network_dir,
    default_output_dir,
    load_analysis_inputs,
    load_network_archive,
    make_run_document,
    render_comparison_report,
    sha256_file,
)
from accessbridge_network_prototype.sensitivity import run_sensitivity_analysis


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build or run the isolated Lucas County network-accessibility prototype."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser(
        "build-network",
        help="Fetch and archive one local OSM drive graph; analysis itself runs offline.",
    )
    build.add_argument("--network-dir", type=Path, default=default_network_dir())

    analyze = subparsers.add_parser(
        "analyze",
        help="Run the analysis from pinned local HRSA, ACS, and OSM graph inputs.",
    )
    analyze.add_argument("--input-dir", type=Path, default=default_input_dir())
    analyze.add_argument("--network-dir", type=Path, default=default_network_dir())
    analyze.add_argument("--output-dir", type=Path, default=default_output_dir())
    analyze.add_argument("--origin-snap-limit-m", type=float, default=1000)
    analyze.add_argument("--facility-snap-limit-m", type=float, default=500)
    analyze.add_argument("--network-cost-cutoff-m", type=float, default=100_000)

    sensitivity = subparsers.add_parser(
        "sensitivity",
        help="Run offline facility-class and snapping-threshold sensitivity analyses.",
    )
    sensitivity.add_argument("--input-dir", type=Path, default=default_input_dir())
    sensitivity.add_argument("--network-dir", type=Path, default=default_network_dir())
    sensitivity.add_argument(
        "--output-dir", type=Path, default=default_output_dir() / "sensitivity_analysis"
    )
    engine_v2 = subparsers.add_parser(
        "engine-v2",
        help="Run the versioned geography-validation and edge-snapping engine.",
    )
    engine_v2.add_argument("--input-dir", type=Path, default=default_input_dir())
    engine_v2.add_argument("--network-dir", type=Path, default=default_network_dir())
    engine_v2.add_argument("--output-dir", type=Path, default=None)
    engine_v2.add_argument("--geography-dir", type=Path, default=None)
    engine_v3 = subparsers.add_parser(
        "engine-v3",
        help="Run the expanded, input-gated network accessibility research engine.",
    )
    engine_v3.add_argument("--input-dir", type=Path, default=default_input_dir())
    engine_v3.add_argument("--network-dir", type=Path, default=default_network_dir())
    engine_v3.add_argument(
        "--output-dir", type=Path, default=default_output_dir() / "engine_v3"
    )
    engine_v3.add_argument("--origin-snap-limit-m", type=float, default=1000)
    engine_v3.add_argument("--facility-snap-limit-m", type=float, default=500)
    engine_v3.add_argument("--network-cost-cutoff-m", type=float, default=100_000)
    spatial = subparsers.add_parser(
        "spatial-statistics",
        help="Calculate reproducible spatial autocorrelation, equity, and regression results.",
    )
    spatial.add_argument(
        "--output-dir", type=Path, default=default_output_dir() / "spatial_statistics"
    )
    spatial.add_argument("--permutations", type=int, default=999)
    spatial.add_argument("--seed", type=int, default=20261215)
    fairml = subparsers.add_parser(
        "fairml-assessment",
        help="Assess validated dataset readiness for predictive fairness analysis.",
    )
    fairml.add_argument("--output-dir", type=Path, default=None)
    healthpredict = subparsers.add_parser(
        "healthpredict-assessment",
        help="Assess validated public-health outcome prediction data readiness.",
    )
    healthpredict.add_argument("--output-dir", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    if args.command == "build-network":
        manifest = build_network_archive(network_dir=args.network_dir)
        print(
            json.dumps(
                {
                    "graph_version": manifest["graph_version"],
                    "graph_id": manifest["graph_id"],
                    "nodes": manifest["software"]["nodes"],
                    "directed_edges": manifest["software"]["directed_edges"],
                    "files": manifest["files"],
                },
                indent=2,
            )
        )
        return
    if args.command == "engine-v2":
        from accessbridge_network_prototype.engine_v2 import (
            ENGINE_OUTPUT_ROOT,
            GEOGRAPHY_DIR,
            prepare_geography_inputs,
            run_engine_v2,
        )

        geography_dir = args.geography_dir or GEOGRAPHY_DIR
        prepare_geography_inputs(geography_dir)
        document, output_path = run_engine_v2(
            input_dir=args.input_dir,
            network_dir=args.network_dir,
            output_root=args.output_dir or ENGINE_OUTPUT_ROOT,
            geography_dir=geography_dir,
        )
        print(
            json.dumps(
                {
                    "run_id": document["run_id"],
                    "output_directory": str(output_path),
                    "summary": document["facility_scenarios"]["all_classes"]["summary"],
                    "geographic_validation": document["geographic_validation"]["summary"],
                },
                indent=2,
            )
        )
        return
    if args.command == "engine-v3":
        from accessbridge_network_prototype.engine_v3 import run_engine_v3

        document, output_path = run_engine_v3(
            input_dir=args.input_dir,
            network_dir=args.network_dir,
            output_root=args.output_dir,
            origin_snap_limit_m=args.origin_snap_limit_m,
            facility_snap_limit_m=args.facility_snap_limit_m,
            network_cutoff_m=args.network_cost_cutoff_m,
        )
        print(
            json.dumps(
                {
                    "run_id": document["run_id"],
                    "output_directory": str(output_path),
                    "scenario_summaries": {
                        name: scenario["summary"]
                        for name, scenario in document["facility_scenarios"].items()
                    },
                    "routing_diagnostics": {
                        name: scenario["routing_diagnostics"]
                        for name, scenario in document["facility_scenarios"].items()
                    },
                },
                indent=2,
            )
        )
        return
    if args.command == "spatial-statistics":
        from accessbridge_network_prototype.spatial_statistics import run_spatial_statistics

        document, output_path = run_spatial_statistics(
            output_root=args.output_dir,
            permutations=args.permutations,
            seed=args.seed,
        )
        print(
            json.dumps(
                {
                    "run_id": document["run_id"],
                    "output_directory": str(output_path),
                    "spatial_weights": document["spatial_weights"],
                    "global_moran": {
                        name: {
                            "I": result.get("global_moran_i"),
                            "permutation_p": result.get("global_moran_permutation_p"),
                            "status": result.get("status"),
                        }
                        for name, result in document["indicator_associations"].items()
                    },
                    "gini_5km": document["equity"]["gini_coefficient_facility_opportunities_5km"],
                    "poverty_quartiles": document["equity"]["access_by_poverty_quartile"],
                    "spatial_regression_status": document["spatial_regression"]["status"],
                },
                indent=2,
            )
        )
        return
    if args.command == "fairml-assessment":
        from accessbridge_network_prototype.fairml import write_fairml_assessment

        document, output_path = write_fairml_assessment(output_root=args.output_dir)
        print(
            json.dumps(
                {
                    "run_id": document["run_id"],
                    "output_directory": str(output_path),
                    "status": document["status"],
                    "study_observations": document["study_observations"],
                    "protected_or_valid_subgroup_attributes_available": document[
                        "protected_or_valid_subgroup_attributes_available"
                    ],
                },
                indent=2,
            )
        )
        return
    if args.command == "healthpredict-assessment":
        from accessbridge_network_prototype.health_predict import write_healthpredict_readiness

        document, output_path = write_healthpredict_readiness(output_root=args.output_dir)
        print(
            json.dumps(
                {
                    "run_id": document["run_id"],
                    "output_directory": str(output_path),
                    "status": document["status"],
                    "study_observations": document["study_observations"],
                    "longitudinal_outcome_series_available": document[
                        "longitudinal_outcome_series_available"
                    ],
                },
                indent=2,
            )
        )
        return

    facilities, hrsa_provenance, demands, acs_provenance = load_analysis_inputs(
        input_dir=args.input_dir
    )
    graph, network_manifest, network_manifest_sha256 = load_network_archive(
        network_dir=args.network_dir
    )
    if args.command == "sensitivity":
        from accessbridge_network_prototype.analysis import prototype_root, repository_root

        hrsa_manifest_path = args.input_dir / "hrsa_source_manifest.json"
        acs_manifest_path = args.input_dir / "acs_source_manifest.json"
        acs_manifest = json.loads(acs_manifest_path.read_text(encoding="utf-8"))
        network_manifest_path = args.network_dir / "network_manifest.json"
        baseline_dir = default_output_dir() / "lucas-network-919dc870fa3d04eb6f6d"
        baseline_results_path = baseline_dir / "accessibility_results.json"
        baseline_report_path = baseline_dir / "comparison_report.md"
        baseline_reference = json.loads(baseline_results_path.read_text(encoding="utf-8"))
        demand_path = args.input_dir / acs_manifest["derived_input"]["path"]
        coordinate_path = repository_root() / acs_manifest["study_area"][
            "coordinate_source"
        ]["path"]
        checksummed_paths = {
            "hrsa_source": args.input_dir
            / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv",
            "hrsa_manifest": hrsa_manifest_path,
            "acs_source": args.input_dir / acs_manifest["source"]["original_filename"],
            "acs_manifest": acs_manifest_path,
            "demand_locations": demand_path,
            "zcta_coordinate_source": coordinate_path,
            "network_manifest": network_manifest_path,
            "original_baseline_results": baseline_results_path,
            "original_baseline_report": baseline_report_path,
            "analysis_code": prototype_root()
            / "src"
            / "accessbridge_network_prototype"
            / "analysis.py",
            "sensitivity_code": prototype_root()
            / "src"
            / "accessbridge_network_prototype"
            / "sensitivity.py",
            "cli_code": Path(__file__),
            "dependency_lock": prototype_root() / "uv.lock",
        }
        for filename in network_manifest["files"]:
            checksummed_paths[f"network_graph:{filename}"] = args.network_dir / filename
        input_checksums = {
            name: sha256_file(path) for name, path in sorted(checksummed_paths.items())
        }
        if input_checksums["network_manifest"] != network_manifest_sha256:
            raise ValueError("Network manifest checksum changed after graph validation")

        document, output_path = run_sensitivity_analysis(
            graph=graph,
            facilities=facilities,
            demand_locations=demands,
            hrsa_provenance=hrsa_provenance,
            acs_provenance=acs_provenance,
            network_manifest=network_manifest,
            network_manifest_sha256=network_manifest_sha256,
            input_checksums=input_checksums,
            output_dir=args.output_dir,
            preserved_baseline_paths={
                "baseline_results": baseline_results_path,
                "baseline_report": baseline_report_path,
            },
            baseline_reference_document=baseline_reference,
        )
        print(
            json.dumps(
                {
                    "analysis_run_id": document["analysis_run_id"],
                    "output_directory": str(output_path),
                    "facility_scenarios": {
                        name: scenario["summary"]
                        for name, scenario in document["facility_scenarios"].items()
                    },
                },
                indent=2,
            )
        )
        return

    settings = {
        "origin_snap_distance_limit_m": args.origin_snap_limit_m,
        "facility_snap_distance_limit_m": args.facility_snap_limit_m,
        "network_cost_cutoff_m": args.network_cost_cutoff_m,
    }
    analysis = analyze_locations(graph, facilities, demands, settings)
    generated_utc = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace(
        "+00:00", "Z"
    )
    document = make_run_document(
        analysis,
        hrsa_provenance,
        acs_provenance,
        network_manifest,
        network_manifest_sha256,
        generated_utc=generated_utc,
    )

    run_dir = args.output_dir / document["run_id"]
    if run_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing prototype output: {run_dir}")
    run_dir.mkdir(parents=True)
    (run_dir / "accessibility_results.json").write_text(
        json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    (run_dir / "comparison_report.md").write_text(
        render_comparison_report(document),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "run_id": document["run_id"],
                "output_directory": str(run_dir),
                "summary": document["summary"],
            },
            indent=2,
        )
    )

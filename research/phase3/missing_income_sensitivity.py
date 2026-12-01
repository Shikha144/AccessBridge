import json
import csv
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
METRICS = ROOT / "data" / "frozen_snapshot" / "20261111T233311Z" / "metrics.json"
OUT = ROOT / "supplementary"

OUT.mkdir(parents=True, exist_ok=True)

with METRICS.open(encoding="utf-8") as f:
    data = json.load(f)

rows = data["rows"]

indicators = {
    "diabetes": ("diabetes_pct", False),
    "high_blood_pressure": ("high_blood_pressure_pct", False),
    "depression": ("depression_pct", False),
    "poverty": ("poverty_rate_pct", False),
    "no_vehicle": ("no_vehicle_household_rate_pct", False),
    "income": ("median_household_income_usd", True),
    "hrsa_distance": ("nearest_hrsa_center_km", False),
}

def midrank_percentile(values, reverse=False):
    valid = [v for v in values if v is not None]
    if reverse:
        valid = [-v for v in valid]

    result = {}
    n = len(valid)

    for value in set(valid):
        below = sum(x < value for x in valid)
        tied = sum(x == value for x in valid)
        result[value] = 100.0 * (below + 0.5 * tied) / n

    return result

def component_scores(records):
    output = {}

    for name, (field, reverse) in indicators.items():
        vals = [
            float(r[field]) if r.get(field) is not None else None
            for r in records
        ]
        ranks = midrank_percentile(vals, reverse)

        output[name] = {}
        for r, value in zip(records, vals):
            output[name][str(r["zcta5"])] = (
                ranks[-value if reverse else value]
                if value is not None else None
            )

    return output

def build_composites(records):
    scores = component_scores(records)
    result = {}

    for r in records:
        z = str(r["zcta5"])

        health_values = [
            scores[k][z]
            for k in ("diabetes", "high_blood_pressure", "depression")
        ]

        social_values = [
            scores[k][z]
            for k in ("poverty", "no_vehicle", "income")
        ]

        proximity = scores["hrsa_distance"][z]

        if any(v is None for v in health_values + social_values) or proximity is None:
            result[z] = None
            continue

        health = sum(health_values) / 3
        social = sum(social_values) / 3
        composite = (health + social + proximity) / 3

        result[z] = {
            "health": health,
            "social": social,
            "proximity": proximity,
            "composite": composite,
        }

    return result

def percentile_ranks(values):
    ranks = midrank_percentile(list(values.values()))
    return {
        key: ranks[value]
        for key, value in values.items()
    }

def spearman(x, y):
    rx = percentile_ranks(x)
    ry = percentile_ranks(y)

    keys = list(x)
    ax = [rx[k] for k in keys]
    ay = [ry[k] for k in keys]

    mx = sum(ax) / len(ax)
    my = sum(ay) / len(ay)

    numerator = sum((a-mx)*(b-my) for a,b in zip(ax,ay))
    denominator = math.sqrt(
        sum((a-mx)**2 for a in ax) *
        sum((b-my)**2 for b in ay)
    )
    return numerator / denominator if denominator else float("nan")

# Published scores are retained from the frozen output.
published = {
    str(r["zcta5"]): float(r["exploratory_composite_score"])
    for r in rows
    if r.get("exploratory_composite_score") is not None
}

# Reconstruct the complete-case scores after excluding ZCTA 43547.
complete_rows = [
    r for r in rows
    if r.get("median_household_income_usd") is not None
]

recomputed = build_composites(complete_rows)
recomputed = {
    z: v["composite"]
    for z, v in recomputed.items()
    if v is not None
}

common = sorted(set(published) & set(recomputed))

if len(common) != 25:
    raise ValueError(f"Expected 25 complete ZCTAs; found {len(common)}")

published_common = {z: published[z] for z in common}
recomputed_common = {z: recomputed[z] for z in common}

pub_rank = percentile_ranks(published_common)
new_rank = percentile_ranks(recomputed_common)

def average_ordinal_ranks(values):
    result = {}
    sorted_values = sorted(values.values())

    for key, value in values.items():
        below = sum(v < value for v in sorted_values)
        tied = sum(v == value for v in sorted_values)
        result[key] = below + (tied + 1) / 2

    return result

pub_order = average_ordinal_ranks(published_common)
new_order = average_ordinal_ranks(recomputed_common)

rank_shifts = [
    abs(new_order[z] - pub_order[z])
    for z in common
]

percentile_shifts = [
    abs(new_rank[z] - pub_rank[z])
    for z in common
]

rho = spearman(published_common, recomputed_common)

output_file = OUT / "Supplementary_missing_income_sensitivity.csv"

with output_file.open("w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)
    writer.writerow([
        "zcta5",
        "published_composite",
        "recomputed_complete_case_composite",
        "published_ordinal_rank",
        "complete_case_ordinal_rank",
        "absolute_ordinal_rank_shift",
        "published_composite_percentile",
        "complete_case_composite_percentile",
        "absolute_percentile_rank_shift",
    ])

    for z in common:
        writer.writerow([
            z,
            f"{published_common[z]:.6f}",
            f"{recomputed_common[z]:.6f}",
            pub_order[z],
            new_order[z],
            abs(new_order[z] - pub_order[z]),
            f"{pub_rank[z]:.6f}",
            f"{new_rank[z]:.6f}",
            f"{percentile_shifts[common.index(z)]:.6f}",
        ])

print("Complete-case ZCTAs:", len(common))
print("Spearman correlation:", f"{rho:.9f}")
print("Mean absolute ordinal rank shift:", f"{sum(rank_shifts)/len(rank_shifts):.6f}")
print("Maximum absolute ordinal rank shift:", max(rank_shifts))
print("Mean absolute percentile-rank shift:", f"{sum(percentile_shifts)/len(percentile_shifts):.6f}")
print("Maximum absolute percentile-rank shift:", f"{max(percentile_shifts):.6f}")
print("Output:", output_file)

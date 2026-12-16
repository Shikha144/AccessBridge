export const ENGINE_V3_DATA_PATH = '/research-engine-v3/data.json';
export const ENGINE_V3_REPORT_PATH = '/research-engine-v3/advanced_report.md';
export const ENGINE_V3_PROVENANCE_PATH = '/research-engine-v3/provenance_manifest.json';
export const ENGINE_V3_SCENARIOS = [
  { id: 'all_classes', label: 'All facility classes' },
  { id: 'without_mobile', label: 'Permanent + Seasonal' },
  { id: 'permanent_only', label: 'Permanent only' },
] as const;

export type EngineV3ScenarioId = (typeof ENGINE_V3_SCENARIOS)[number]['id'];

export interface EngineV3OriginResult {
  zcta5: string;
  population_estimate_complete_zcta: number;
  network_status: string;
  origin_snap_status: string;
  nearest_facility_id: string | null;
  nearest_facility_class: string | null;
  nearest_network_path_distance_m: number | null;
  cumulative_facility_opportunities_within_m: Record<string, number>;
  hansen_count_potential_by_decay_scale_m: Record<string, number>;
}

export interface EngineV3Scenario {
  label: string;
  eligible_facility_count: number;
  eligible_facility_counts_by_type: Record<string, number>;
  summary: {
    population_weighted_facility_opportunities_within_m: Record<string, number>;
    population_weighted_hansen_count_potential: Record<string, number>;
    population_with_zero_facility_opportunities_within_m: Record<string, {
      population_estimate: number;
      population_pct: number | null;
      zcta_count: number;
      interpretation: string;
    }>;
  };
  routing_diagnostics: {
    origin_snap_failures: number;
    origin_snapped_but_unreachable: number;
    origin_reachable: number;
    facility_snap_failures: number;
    failed_facility_ids: string[];
  };
  origin_results: Map<string, EngineV3OriginResult>;
}

export interface EngineV3ResearchData {
  schema_version: 1;
  engine_version: '3.0.0';
  run_id: string;
  generated_utc: string;
  study_area: {
    name: string;
    county_fips: '39095';
    zcta_count: 26;
    population_estimate_sum_complete_zctas: number;
    population_description: string;
  };
  method_settings: {
    mode: 'driving';
    network_cost: string;
    network_cost_cutoff_m: number;
    opportunity_cutoffs_m: number[];
    hansen_exponential_decay_scales_m: number[];
    facility_opportunity_weight: string;
    population_weight: string;
  };
  measure_support: Record<string, { status: string; reason?: string } | boolean | string | number | string[]>;
  facility_scenarios: Record<EngineV3ScenarioId, EngineV3Scenario>;
}

type JsonRecord = Record<string, unknown>;

function record(value: unknown, label: string): JsonRecord {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error(`${label} must be an object`);
  }
  return value as JsonRecord;
}

function string(value: unknown, label: string): string {
  if (typeof value !== 'string' || value.length === 0) throw new Error(`${label} must be a non-empty string`);
  return value;
}

function nonnegative(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
    throw new Error(`${label} must be a finite non-negative number`);
  }
  return value;
}

function optionalNonnegative(value: unknown, label: string): number | null {
  return value == null ? null : nonnegative(value, label);
}

function validateNumberMap(value: unknown, label: string): Record<string, number> {
  const values = record(value, label);
  return Object.fromEntries(
    Object.entries(values).map(([key, amount]) => [key, nonnegative(amount, `${label}.${key}`)]),
  );
}

function validateOrigin(value: unknown, scenarioId: string): EngineV3OriginResult {
  const row = record(value, `${scenarioId} origin row`);
  const zcta5 = string(row.zcta5, `${scenarioId}.zcta5`);
  if (!/^\d{5}$/.test(zcta5)) throw new Error(`${scenarioId} has invalid ZCTA identifier ${zcta5}`);
  const population = nonnegative(row.population_estimate_complete_zcta, `${scenarioId}.${zcta5}.population`);
  if (!Number.isInteger(population)) throw new Error(`${scenarioId}.${zcta5} population must be an integer`);
  const networkStatus = string(row.network_status, `${scenarioId}.${zcta5}.network_status`);
  const originSnapStatus = string(row.origin_snap_status, `${scenarioId}.${zcta5}.origin_snap_status`);
  const facilityId = row.nearest_facility_id == null ? null : string(row.nearest_facility_id, `${scenarioId}.${zcta5}.nearest_facility_id`);
  const facilityClass = row.nearest_facility_class == null ? null : string(row.nearest_facility_class, `${scenarioId}.${zcta5}.nearest_facility_class`);
  return {
    zcta5,
    population_estimate_complete_zcta: population,
    network_status: networkStatus,
    origin_snap_status: originSnapStatus,
    nearest_facility_id: facilityId,
    nearest_facility_class: facilityClass,
    nearest_network_path_distance_m: optionalNonnegative(row.nearest_network_path_distance_m, `${scenarioId}.${zcta5}.nearest_network_path_distance_m`),
    cumulative_facility_opportunities_within_m: validateNumberMap(
      row.cumulative_facility_opportunities_within_m,
      `${scenarioId}.${zcta5}.opportunities`,
    ),
    hansen_count_potential_by_decay_scale_m: validateNumberMap(
      row.hansen_count_potential_by_decay_scale_m,
      `${scenarioId}.${zcta5}.hansen`,
    ),
  };
}

function validateScenario(value: unknown, id: EngineV3ScenarioId, zctas: Set<string>): EngineV3Scenario {
  const raw = record(value, `Engine v3 scenario ${id}`);
  if (!Array.isArray(raw.origin_results)) throw new Error(`Scenario ${id} origin_results must be an array`);
  const originResults = new Map<string, EngineV3OriginResult>();
  for (const rawRow of raw.origin_results) {
    const row = validateOrigin(rawRow, id);
    if (!zctas.has(row.zcta5) || originResults.has(row.zcta5)) {
      throw new Error(`Scenario ${id} has an unmatched or duplicate ZCTA ${row.zcta5}`);
    }
    originResults.set(row.zcta5, row);
  }
  if (originResults.size !== zctas.size || [...zctas].some((id) => !originResults.has(id))) {
    throw new Error(`Scenario ${id} must contain one result for every study ZCTA`);
  }
  const counts = record(raw.eligible_facility_counts_by_type, `${id} facility counts`);
  const diagnostics = record(raw.routing_diagnostics, `${id} routing diagnostics`);
  const summary = record(raw.summary, `${id} summary`);
  const gapsValue = record(summary.population_with_zero_facility_opportunities_within_m, `${id} distance gaps`);
  const gaps = Object.fromEntries(Object.entries(gapsValue).map(([cutoff, value]) => {
    const gap = record(value, `${id} gap ${cutoff}`);
    const pct = optionalNonnegative(gap.population_pct, `${id}.gap.${cutoff}.population_pct`);
    return [cutoff, {
      population_estimate: nonnegative(gap.population_estimate, `${id}.gap.${cutoff}.population_estimate`),
      population_pct: pct,
      zcta_count: nonnegative(gap.zcta_count, `${id}.gap.${cutoff}.zcta_count`),
      interpretation: string(gap.interpretation, `${id}.gap.${cutoff}.interpretation`),
    }];
  }));
  const failedFacilityIds = diagnostics.failed_facility_ids;
  if (!Array.isArray(failedFacilityIds) || failedFacilityIds.some((item) => typeof item !== 'string')) {
    throw new Error(`${id}.failed_facility_ids must be an array of strings`);
  }
  return {
    label: string(raw.label, `${id}.label`),
    eligible_facility_count: nonnegative(raw.eligible_facility_count, `${id}.eligible_facility_count`),
    eligible_facility_counts_by_type: validateNumberMap(counts, `${id}.facility_counts`),
    summary: {
      population_weighted_facility_opportunities_within_m: validateNumberMap(
        summary.population_weighted_facility_opportunities_within_m,
        `${id}.weighted_opportunities`,
      ),
      population_weighted_hansen_count_potential: validateNumberMap(
        summary.population_weighted_hansen_count_potential,
        `${id}.weighted_hansen`,
      ),
      population_with_zero_facility_opportunities_within_m: gaps,
    },
    routing_diagnostics: {
      origin_snap_failures: nonnegative(diagnostics.origin_snap_failures, `${id}.origin_snap_failures`),
      origin_snapped_but_unreachable: nonnegative(diagnostics.origin_snapped_but_unreachable, `${id}.origin_snapped_but_unreachable`),
      origin_reachable: nonnegative(diagnostics.origin_reachable, `${id}.origin_reachable`),
      facility_snap_failures: nonnegative(diagnostics.facility_snap_failures, `${id}.facility_snap_failures`),
      failed_facility_ids: [...failedFacilityIds] as string[],
    },
    origin_results: originResults,
  };
}

export function parseEngineV3ResearchData(value: unknown, expectedZctas: Iterable<string>): EngineV3ResearchData {
  const data = record(value, 'Engine v3 results');
  if (data.schema_version !== 1 || data.engine_version !== '3.0.0'
      || typeof data.run_id !== 'string'
      || !/^lucas-engine-v3\.0\.0-[a-f0-9]{20}$/.test(data.run_id)) {
    throw new Error('Engine v3 schema, version, or run ID is invalid');
  }
  const study = record(data.study_area, 'Engine v3 study area');
  if (study.county_fips !== '39095' || study.zcta_count !== 26) {
    throw new Error('Engine v3 data does not describe the validated Lucas County study');
  }
  const zctas = new Set(expectedZctas);
  if (zctas.size !== 26 || [...zctas].some((id) => !/^\d{5}$/.test(id))) {
    throw new Error('Expected 26 valid five-digit study ZCTA identifiers');
  }
  const settings = record(data.method_settings, 'Engine v3 method settings');
  const cutoffs = Array.isArray(settings.opportunity_cutoffs_m)
    ? settings.opportunity_cutoffs_m.map((v, i) => nonnegative(v, `opportunity cutoff ${i}`))
    : [];
  const scales = Array.isArray(settings.hansen_exponential_decay_scales_m)
    ? settings.hansen_exponential_decay_scales_m.map((v, i) => nonnegative(v, `Hansen scale ${i}`))
    : [];
  if (settings.mode !== 'driving' || !cutoffs.length || !scales.length
      || cutoffs.some((value) => value <= 0) || scales.some((value) => value <= 0)
      || new Set(cutoffs).size !== cutoffs.length || new Set(scales).size !== scales.length) {
    throw new Error('Engine v3 method settings are incomplete or unsupported');
  }
  const scenarios = record(data.facility_scenarios, 'Engine v3 facility scenarios');
  const parsedScenarios = {} as Record<EngineV3ScenarioId, EngineV3Scenario>;
  for (const { id } of ENGINE_V3_SCENARIOS) {
    parsedScenarios[id] = validateScenario(scenarios[id], id, zctas);
  }
  const supportRaw = record(data.measure_support, 'Engine v3 supported measures');
  const measureSupport = Object.fromEntries(Object.entries(supportRaw).map(([name, value]) => {
    if (typeof value === 'boolean' || typeof value === 'string') return [name, value];
    if (typeof value === 'number' && Number.isFinite(value)) return [name, value];
    if (Array.isArray(value) && value.every((item) => typeof item === 'string')) return [name, value];
    const measure = record(value, `measure ${name}`);
    return [name, {
      status: string(measure.status, `${name}.status`),
      ...(typeof measure.reason === 'string' ? { reason: measure.reason } : {}),
    }];
  }));
  const generatedUtc = string(data.generated_utc, 'Engine v3 generated_utc');
  if (!Number.isFinite(Date.parse(generatedUtc))) throw new Error('Engine v3 generated_utc is invalid');
  return {
    schema_version: 1,
    engine_version: '3.0.0',
    run_id: data.run_id,
    generated_utc: generatedUtc,
    study_area: {
      name: string(study.name, 'Study area name'),
      county_fips: '39095',
      zcta_count: 26,
      population_estimate_sum_complete_zctas: nonnegative(
        study.population_estimate_sum_complete_zctas,
        'Complete-ZCTA population sum',
      ),
      population_description: string(study.population_description, 'Population description'),
    },
    method_settings: {
      mode: 'driving',
      network_cost: string(settings.network_cost, 'Network cost definition'),
      network_cost_cutoff_m: nonnegative(settings.network_cost_cutoff_m, 'Network cost cutoff'),
      opportunity_cutoffs_m: cutoffs,
      hansen_exponential_decay_scales_m: scales,
      facility_opportunity_weight: string(settings.facility_opportunity_weight, 'Facility opportunity definition'),
      population_weight: string(settings.population_weight, 'Population weighting definition'),
    },
    measure_support: measureSupport,
    facility_scenarios: parsedScenarios,
  };
}

export async function loadEngineV3ResearchData(expectedZctas: Iterable<string>): Promise<EngineV3ResearchData> {
  const response = await fetch(ENGINE_V3_DATA_PATH);
  if (!response.ok) throw new Error(`Engine v3 data request failed: HTTP ${response.status}`);
  return parseEngineV3ResearchData(await response.json(), expectedZctas);
}

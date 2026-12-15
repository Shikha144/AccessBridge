import type { FeatureCollection as StudyFeatureCollection, ResearchFeature } from './researchData';

export const ENGINE_V2_DATA_PATH = '/research-engine-v2/data.json';
export const ENGINE_V2_GEOMETRY_PATH = '/ohio-research/study_areas.geojson';
export const ENGINE_V2_REPORT_PATH = '/research-engine-v2/engine_report.md';
export const ENGINE_V2_PROVENANCE_PATH = '/research-engine-v2/engine_provenance.json';
export const ENGINE_V2_RUN_ID = 'lucas-engine-v2.0.0-e02baa2c0932b3123236';

export const ENGINE_V2_SCENARIOS = [
  { id: 'all_classes', label: 'All facility classes' },
  { id: 'without_mobile', label: 'Permanent + Seasonal' },
  { id: 'permanent_only', label: 'Permanent only' },
] as const;

export type EngineV2ScenarioId = (typeof ENGINE_V2_SCENARIOS)[number]['id'];
export type EngineV2DistanceKey = 'network_path_distance_m' | 'network_distance_including_snap_connectors_m';

export interface EngineV2ScenarioRow {
  zcta5: string;
  population_estimate: number;
  network_status: string | null;
  origin_snap_status: string | null;
  origin_snap_distance_m: number | null;
  facility_snap_status: string | null;
  facility_snap_distance_m: number | null;
  network_nearest_facility_id: string | null;
  network_nearest_facility_location_type: string | null;
  straight_line_distance_to_selected_facility_m: number | null;
  network_path_distance_m: number | null;
  snap_connector_distance_m: number | null;
  network_distance_including_snap_connectors_m: number | null;
  connection_validation: string | null;
}

export interface EngineV2Scenario {
  label: string;
  eligible_facility_count: number;
  eligible_facility_counts_by_type: Record<string, number>;
  summary: {
    reachable_origin_count?: number;
    total_population_estimate_complete_zctas?: number;
    reachable_population_estimate?: number;
    network_path?: { population_weighted?: { mean?: number | null } };
    network_including_connectors?: { population_weighted?: { mean?: number | null } };
    straight_line_same_destination?: { population_weighted?: { mean?: number | null } };
  };
  rows: Map<string, EngineV2ScenarioRow>;
}

export interface EngineV2ResearchData {
  schema_version: 1;
  engine_version: '2.0.0';
  run_id: typeof ENGINE_V2_RUN_ID;
  generated_utc: string;
  study_area: {
    name: string;
    county_fips: string;
    zcta_count: number;
    population_estimate_sum_complete_zctas: number;
    zctas_crossing_county_boundaries: number;
    population_description: string;
  };
  inputs: {
    hrsa_vintage: string;
    acs_dataset: string;
    network_graph_version: string;
    network_graph_retrieved_utc: string;
    raw_osm_extract_archived: boolean;
  };
  warnings: Record<string, string>;
  scenarios: Record<EngineV2ScenarioId, EngineV2Scenario>;
  features: StudyFeatureCollection;
  bounds: [[number, number], [number, number]];
}

const REQUIRED_WARNING_IDS = ['43412', '43547', '43620'] as const;
const DISTANCE_FIELDS = [
  'origin_snap_distance_m',
  'facility_snap_distance_m',
  'straight_line_distance_to_selected_facility_m',
  'network_path_distance_m',
  'snap_connector_distance_m',
  'network_distance_including_snap_connectors_m',
] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function requireRecord(value: unknown, label: string): Record<string, unknown> {
  if (!isRecord(value)) throw new Error(`${label} must be an object`);
  return value;
}

function requireString(value: unknown, label: string): string {
  if (typeof value !== 'string' || value.length === 0) throw new Error(`${label} must be a non-empty string`);
  return value;
}

function requireNonnegativeNumber(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
    throw new Error(`${label} must be a finite non-negative number`);
  }
  return value;
}

function optionalDistance(value: unknown, label: string): number | null {
  if (value === null || value === undefined) return null;
  return requireNonnegativeNumber(value, label);
}

function parseScenarioRow(value: unknown, scenario: string): EngineV2ScenarioRow {
  const row = requireRecord(value, `Scenario ${scenario} row`);
  const zcta5 = requireString(row.zcta5, `${scenario}.zcta5`);
  if (!/^\d{5}$/.test(zcta5)) throw new Error(`Scenario ${scenario} has invalid ZCTA identifier ${zcta5}`);
  const population = requireNonnegativeNumber(row.population_estimate, `${scenario}.${zcta5}.population_estimate`);
  if (!Number.isInteger(population)) throw new Error(`Scenario ${scenario} has non-integer population for ${zcta5}`);
  for (const field of DISTANCE_FIELDS) optionalDistance(row[field], `${scenario}.${zcta5}.${field}`);
  for (const field of ['network_status', 'origin_snap_status', 'facility_snap_status'] as const) {
    if (row[field] !== null && row[field] !== undefined && typeof row[field] !== 'string') {
      throw new Error(`Scenario ${scenario}.${zcta5}.${field} must be a string or null`);
    }
  }
  for (const field of ['network_nearest_facility_id', 'network_nearest_facility_location_type', 'connection_validation'] as const) {
    if (row[field] !== null && row[field] !== undefined && typeof row[field] !== 'string') {
      throw new Error(`Scenario ${scenario}.${zcta5}.${field} must be a string or null`);
    }
  }
  return {
    zcta5,
    population_estimate: population,
    network_status: (row.network_status as string | null | undefined) ?? null,
    origin_snap_status: (row.origin_snap_status as string | null | undefined) ?? null,
    origin_snap_distance_m: optionalDistance(row.origin_snap_distance_m, `${scenario}.${zcta5}.origin_snap_distance_m`),
    facility_snap_status: (row.facility_snap_status as string | null | undefined) ?? null,
    facility_snap_distance_m: optionalDistance(row.facility_snap_distance_m, `${scenario}.${zcta5}.facility_snap_distance_m`),
    network_nearest_facility_id: (row.network_nearest_facility_id as string | null | undefined) ?? null,
    network_nearest_facility_location_type: (row.network_nearest_facility_location_type as string | null | undefined) ?? null,
    straight_line_distance_to_selected_facility_m: optionalDistance(row.straight_line_distance_to_selected_facility_m, `${scenario}.${zcta5}.straight_line_distance_to_selected_facility_m`),
    network_path_distance_m: optionalDistance(row.network_path_distance_m, `${scenario}.${zcta5}.network_path_distance_m`),
    snap_connector_distance_m: optionalDistance(row.snap_connector_distance_m, `${scenario}.${zcta5}.snap_connector_distance_m`),
    network_distance_including_snap_connectors_m: optionalDistance(row.network_distance_including_snap_connectors_m, `${scenario}.${zcta5}.network_distance_including_snap_connectors_m`),
    connection_validation: (row.connection_validation as string | null | undefined) ?? null,
  };
}

function parseSummary(value: unknown, scenario: string): EngineV2Scenario['summary'] {
  const summary = requireRecord(value, `Scenario ${scenario} summary`);
  const parsed: EngineV2Scenario['summary'] = {};
  for (const field of ['reachable_origin_count', 'total_population_estimate_complete_zctas', 'reachable_population_estimate'] as const) {
    if (summary[field] !== undefined) parsed[field] = requireNonnegativeNumber(summary[field], `${scenario}.summary.${field}`);
  }
  for (const field of ['network_path', 'network_including_connectors', 'straight_line_same_destination'] as const) {
    const measure = summary[field];
    if (measure === undefined) continue;
    const measureRecord = requireRecord(measure, `${scenario}.summary.${field}`);
    const weighted = measureRecord.population_weighted;
    if (weighted === undefined) continue;
    const weightedRecord = requireRecord(weighted, `${scenario}.summary.${field}.population_weighted`);
    const mean = weightedRecord.mean;
    if (mean !== undefined) {
      const validatedMean = mean === null
        ? null
        : requireNonnegativeNumber(mean, `${scenario}.summary.${field}.mean`);
      const weightedMean = { population_weighted: { mean: validatedMean } };
      if (field === 'network_path') parsed.network_path = weightedMean;
      else if (field === 'network_including_connectors') parsed.network_including_connectors = weightedMean;
      else parsed.straight_line_same_destination = weightedMean;
    }
  }
  return parsed;
}

export function parseEngineV2ResearchBundle(dataValue: unknown, geometryValue: unknown): EngineV2ResearchData {
  const data = requireRecord(dataValue, 'Engine v2 research data');
  if (data.schema_version !== 1 || data.engine_version !== '2.0.0' || data.run_id !== ENGINE_V2_RUN_ID) {
    throw new Error('Engine v2 research data version or run ID is not the expected immutable run');
  }
  const study = requireRecord(data.study_area, 'Engine v2 study area');
  const inputs = requireRecord(data.inputs, 'Engine v2 inputs');
  if (study.county_fips !== '39095' || study.zcta_count !== 26) {
    throw new Error('Engine v2 data is not the validated 26-ZCTA Lucas County study');
  }
  const geography = requireRecord(geometryValue, 'Study-area GeoJSON');
  if (geography.type !== 'FeatureCollection' || !Array.isArray(geography.features)) {
    throw new Error('Study-area geometry must be a GeoJSON FeatureCollection');
  }
  const features = geography.features as ResearchFeature[];
  const featureById = new Map<string, ResearchFeature>();
  const bounds = [[180, 90], [-180, -90]] as [[number, number], [number, number]];
  for (const feature of features) {
    const properties = requireRecord(feature?.properties, 'Study-area feature properties');
    const id = requireString(properties.zcta5, 'Study-area ZCTA identifier');
    if (!/^\d{5}$/.test(id) || featureById.has(id)) {
      throw new Error(`Study-area geometry has an invalid or duplicate ZCTA identifier: ${id}`);
    }
    if (String(properties.county_fips) !== '39095') continue;
    featureById.set(id, feature);
    const coordinates = feature.geometry?.coordinates;
    if (!coordinates) throw new Error(`Study-area geometry is missing for ZCTA ${id}`);
    collectBounds(coordinates, bounds);
  }
  if (featureById.size !== 26) throw new Error(`Expected 26 Lucas County geometries; found ${featureById.size}`);

  const scenariosValue = requireRecord(data.scenarios, 'Engine v2 scenarios');
  const scenarios = {} as Record<EngineV2ScenarioId, EngineV2Scenario>;
  for (const definition of ENGINE_V2_SCENARIOS) {
    const rawScenario = requireRecord(scenariosValue[definition.id], `Scenario ${definition.id}`);
    const rowsValue = rawScenario.rows;
    if (!Array.isArray(rowsValue)) throw new Error(`Scenario ${definition.id} rows must be an array`);
    const rows = new Map<string, EngineV2ScenarioRow>();
    for (const rawRow of rowsValue) {
      const row = parseScenarioRow(rawRow, definition.id);
      if (rows.has(row.zcta5) || !featureById.has(row.zcta5)) {
        throw new Error(`Scenario ${definition.id} has a duplicate or unmatched ZCTA ${row.zcta5}`);
      }
      rows.set(row.zcta5, row);
    }
    if (rows.size !== featureById.size || [...featureById.keys()].some((id) => !rows.has(id))) {
      throw new Error(`Scenario ${definition.id} does not match all 26 study-area ZCTAs`);
    }
    const counts = requireRecord(rawScenario.eligible_facility_counts_by_type, `${definition.id} facility classes`);
    const classCounts: Record<string, number> = {};
    for (const [key, count] of Object.entries(counts)) classCounts[key] = requireNonnegativeNumber(count, `${definition.id}.${key}`);
    scenarios[definition.id] = {
      label: requireString(rawScenario.label, `${definition.id}.label`),
      eligible_facility_count: requireNonnegativeNumber(rawScenario.eligible_facility_count, `${definition.id}.eligible_facility_count`),
      eligible_facility_counts_by_type: classCounts,
      summary: parseSummary(rawScenario.summary, definition.id),
      rows,
    };
  }

  const warningsValue = requireRecord(data.warnings, 'Engine v2 interpretation warnings');
  const warnings: Record<string, string> = {};
  for (const id of REQUIRED_WARNING_IDS) warnings[id] = requireString(warningsValue[id], `Warning for ZCTA ${id}`);
  const validDate = requireString(data.generated_utc, 'Engine v2 generated_utc');
  if (!Number.isFinite(Date.parse(validDate))) throw new Error('Engine v2 generated_utc is not a valid date');
  if (typeof inputs.raw_osm_extract_archived !== 'boolean') throw new Error('Engine v2 OSM archive status must be boolean');

  return {
    schema_version: 1,
    engine_version: '2.0.0',
    run_id: ENGINE_V2_RUN_ID,
    generated_utc: validDate,
    study_area: {
      name: requireString(study.name, 'Study area name'),
      county_fips: '39095',
      zcta_count: 26,
      population_estimate_sum_complete_zctas: requireNonnegativeNumber(study.population_estimate_sum_complete_zctas, 'Complete-ZCTA population sum'),
      zctas_crossing_county_boundaries: requireNonnegativeNumber(study.zctas_crossing_county_boundaries, 'Cross-boundary ZCTA count'),
      population_description: requireString(study.population_description, 'Population description'),
    },
    inputs: {
      hrsa_vintage: requireString(inputs.hrsa_vintage, 'HRSA source vintage'),
      acs_dataset: requireString(inputs.acs_dataset, 'ACS data vintage'),
      network_graph_version: requireString(inputs.network_graph_version, 'Network graph version'),
      network_graph_retrieved_utc: requireString(inputs.network_graph_retrieved_utc, 'Network graph retrieval timestamp'),
      raw_osm_extract_archived: inputs.raw_osm_extract_archived,
    },
    warnings,
    scenarios,
    features: {
      type: 'FeatureCollection',
      features: [...featureById.values()],
    },
    bounds,
  };
}

function collectBounds(value: unknown, bounds: [[number, number], [number, number]]) {
  if (!Array.isArray(value)) return;
  if (value.length >= 2 && typeof value[0] === 'number' && typeof value[1] === 'number') {
    const [longitude, latitude] = value;
    if (!Number.isFinite(longitude) || !Number.isFinite(latitude) || longitude < -180 || longitude > 180 || latitude < -90 || latitude > 90) {
      throw new Error('Study-area geometry contains invalid WGS84 coordinates');
    }
    bounds[0][0] = Math.min(bounds[0][0], longitude);
    bounds[0][1] = Math.min(bounds[0][1], latitude);
    bounds[1][0] = Math.max(bounds[1][0], longitude);
    bounds[1][1] = Math.max(bounds[1][1], latitude);
    return;
  }
  for (const child of value) collectBounds(child, bounds);
}

export async function loadEngineV2ResearchData(): Promise<EngineV2ResearchData> {
  const [dataResponse, geometryResponse] = await Promise.all([
    fetch(ENGINE_V2_DATA_PATH),
    fetch(ENGINE_V2_GEOMETRY_PATH),
  ]);
  if (!dataResponse.ok) throw new Error(`Engine v2 data request failed: HTTP ${dataResponse.status}`);
  if (!geometryResponse.ok) throw new Error(`Lucas County geometry request failed: HTTP ${geometryResponse.status}`);
  const [data, geometry] = await Promise.all([dataResponse.json(), geometryResponse.json()]);
  return parseEngineV2ResearchBundle(data, geometry);
}

export function selectedEngineV2Rows(data: EngineV2ResearchData, scenarioId: EngineV2ScenarioId) {
  return data.scenarios[scenarioId].rows;
}

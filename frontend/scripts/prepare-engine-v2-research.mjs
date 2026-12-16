import { createHash } from 'node:crypto';
import { copyFile, mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptPath = fileURLToPath(import.meta.url);
const frontendRoot = resolve(dirname(scriptPath), '..');
const repositoryRoot = resolve(frontendRoot, '..');
const runId = 'lucas-engine-v2.0.0-e02baa2c0932b3123236';
const runDirectory = resolve(
  repositoryRoot,
  'research',
  'network_accessibility_prototype',
  'outputs',
  'lucas_county',
  'engine_v2',
  runId,
);
const publicDirectory = resolve(frontendRoot, 'public', 'research-engine-v2');
const engineResultsPath = resolve(runDirectory, 'engine_results.json');
const sourceProvenancePath = resolve(runDirectory, 'provenance_manifest.json');
const sourceReportPath = resolve(runDirectory, 'engine_report.md');
const sourceGeometryPath = resolve(frontendRoot, 'public', 'ohio-research', 'study_areas.geojson');

const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');
const stableStringify = (value) => `${JSON.stringify(value, null, 2)}\n`;
const requireObject = (value, label) => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error(`${label} must be a JSON object`);
  }
  return value;
};

const resultsBytes = await readFile(engineResultsPath);
const provenanceBytes = await readFile(sourceProvenancePath);
const reportBytes = await readFile(sourceReportPath);
const geometryBytes = await readFile(sourceGeometryPath);
const results = requireObject(JSON.parse(resultsBytes), 'Engine v2 results');
const provenance = requireObject(JSON.parse(provenanceBytes), 'Engine v2 provenance');
const studyGeometry = requireObject(JSON.parse(geometryBytes), 'Existing study-area geometry');

if (results.run_id !== runId || provenance.run_id !== runId) {
  throw new Error(`Expected immutable Engine v2 run ${runId}`);
}
if (results.engine_version !== '2.0.0' || results.study_area?.county_fips !== '39095') {
  throw new Error('Engine v2 version or Lucas County study metadata does not match');
}
if (studyGeometry.type !== 'FeatureCollection' || !Array.isArray(studyGeometry.features)) {
  throw new Error('Existing study-area GeoJSON is malformed');
}

const expectedZctas = new Set(
  studyGeometry.features
    .filter((feature) => String(feature.properties?.county_fips) === '39095')
    .map((feature) => feature.properties?.zcta5),
);
if (expectedZctas.size !== 26 || expectedZctas.has(undefined)) {
  throw new Error('Expected 26 valid Lucas County ZCTA features in existing study geometry');
}

const scenarioNames = ['all_classes', 'without_mobile', 'permanent_only'];
const fields = [
  'zcta5',
  'population_estimate',
  'network_status',
  'origin_snap_status',
  'origin_snap_distance_m',
  'facility_snap_status',
  'facility_snap_distance_m',
  'network_nearest_facility_id',
  'network_nearest_facility_location_type',
  'straight_line_distance_to_selected_facility_m',
  'network_path_distance_m',
  'snap_connector_distance_m',
  'network_distance_including_snap_connectors_m',
  'connection_validation',
];
const scenarios = {};

for (const name of scenarioNames) {
  const scenario = results.facility_scenarios?.[name];
  if (!scenario || !Array.isArray(scenario.origin_results)) {
    throw new Error(`Missing Engine v2 scenario ${name}`);
  }
  const rows = scenario.origin_results.map((row) => {
    if (!expectedZctas.has(row.zcta5)) {
      throw new Error(`Unexpected Engine v2 ZCTA identifier ${row.zcta5}`);
    }
    return Object.fromEntries(fields.map((field) => [field, row[field] ?? null]));
  });
  if (rows.length !== 26 || new Set(rows.map((row) => row.zcta5)).size !== 26) {
    throw new Error(`Scenario ${name} must have one result for each of the 26 study ZCTAs`);
  }
  scenarios[name] = {
    label: scenario.label,
    eligible_facility_count: scenario.eligible_facility_count,
    eligible_facility_counts_by_type: scenario.eligible_facility_counts_by_type,
    summary: scenario.summary,
    rows,
  };
}

const data = {
  schema_version: 1,
  engine_version: results.engine_version,
  run_id: results.run_id,
  generated_utc: results.generated_utc,
  study_area: results.study_area,
  inputs: {
    hrsa_vintage: results.input_provenance.hrsa.vintage_label,
    acs_dataset: results.input_provenance.acs.dataset,
    network_graph_version: results.network.graph_version,
    network_graph_retrieved_utc: results.network.source.retrieved_completed_utc,
    raw_osm_extract_archived: results.network.source.raw_osm_extract_archived,
  },
  warnings: results.exception_notes,
  scenarios,
};

const outputDataBytes = Buffer.from(stableStringify(data));
await mkdir(publicDirectory, { recursive: true });
await writeFile(resolve(publicDirectory, 'data.json'), outputDataBytes);
await copyFile(sourceReportPath, resolve(publicDirectory, 'engine_report.md'));
await copyFile(sourceProvenancePath, resolve(publicDirectory, 'engine_provenance.json'));

const outputManifest = {
  schema_version: 1,
  source_run_id: runId,
  source_files: {
    engine_results_json_sha256: sha256(resultsBytes),
    engine_provenance_manifest_sha256: sha256(provenanceBytes),
    engine_report_sha256: sha256(reportBytes),
    existing_study_areas_geojson_sha256: sha256(geometryBytes),
  },
  derived_data_sha256: sha256(outputDataBytes),
  derivation_script: 'frontend/scripts/prepare-engine-v2-research.mjs',
  geometry_source: '/ohio-research/study_areas.geojson (reused; not copied)',
  omitted_source_artifacts: [
    'network_edges.geojson',
    'diagnostic route and connector GeoJSON',
    'figures and nonessential baseline result fields',
  ],
  public_artifacts: {
    data_json_sha256: sha256(outputDataBytes),
    engine_report_sha256: sha256(reportBytes),
    engine_provenance_sha256: sha256(provenanceBytes),
  },
};
await writeFile(
  resolve(publicDirectory, 'integration_manifest.json'),
  Buffer.from(stableStringify(outputManifest)),
);

console.log(`Prepared isolated Engine v2 frontend data for ${runId}`);

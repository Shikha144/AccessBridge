import { constants as fsConstants } from 'node:fs';
import { createHash } from 'node:crypto';
import { copyFile, mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptPath = fileURLToPath(import.meta.url);
const frontendRoot = resolve(dirname(scriptPath), '..');
const repositoryRoot = resolve(frontendRoot, '..');
const prototypeRoot = resolve(repositoryRoot, 'research', 'network_accessibility_prototype');
const runId = process.argv[2];
if (!runId || !/^lucas-engine-v3\.0\.0-[a-f0-9]{20}$/.test(runId)) {
  throw new Error('Pass the exact Engine v3 run ID as the first argument.');
}

const runDirectory = resolve(prototypeRoot, 'outputs', 'lucas_county', 'engine_v3', runId);
const publicDirectory = resolve(frontendRoot, 'public', 'research-engine-v3');
const sourceResultsPath = resolve(runDirectory, 'advanced_results.json');
const sourceProvenancePath = resolve(runDirectory, 'provenance_manifest.json');
const sourceReportPath = resolve(runDirectory, 'advanced_report.md');
const sourceResultsBytes = await readFile(sourceResultsPath);
const sourceProvenanceBytes = await readFile(sourceProvenancePath);
const sourceReportBytes = await readFile(sourceReportPath);
const results = JSON.parse(sourceResultsBytes);
const provenance = JSON.parse(sourceProvenanceBytes);
const hash = (bytes) => createHash('sha256').update(bytes).digest('hex');
const stableStringify = (value) => `${JSON.stringify(value, null, 2)}\n`;

if (results.run_id !== runId || provenance.run_id !== runId || results.engine_version !== '3.0.0') {
  throw new Error('Engine v3 output identity does not match the selected run.');
}
if (provenance.output_checksums?.['advanced_results.json']?.sha256 !== hash(sourceResultsBytes)
    || provenance.output_checksums?.['advanced_report.md']?.sha256 !== hash(sourceReportBytes)) {
  throw new Error('Engine v3 source output checksums do not match its provenance manifest.');
}

const expectedScenarios = ['all_classes', 'without_mobile', 'permanent_only'];
const scenarios = {};
for (const name of expectedScenarios) {
  const scenario = results.facility_scenarios?.[name];
  if (!scenario || !Array.isArray(scenario.origin_results) || scenario.origin_results.length !== 26) {
    throw new Error(`Engine v3 scenario ${name} is missing results for all 26 ZCTAs.`);
  }
  const ids = new Set(scenario.origin_results.map((row) => row.zcta5));
  if (ids.size !== 26 || [...ids].some((id) => !/^\d{5}$/.test(id))) {
    throw new Error(`Engine v3 scenario ${name} has invalid or duplicate ZCTA identifiers.`);
  }
  scenarios[name] = {
    label: scenario.label,
    eligible_facility_count: scenario.eligible_facility_count,
    eligible_facility_counts_by_type: scenario.eligible_facility_counts_by_type,
    summary: scenario.summary,
    routing_diagnostics: scenario.routing_diagnostics,
    origin_results: scenario.origin_results.map((row) => ({
      zcta5: row.zcta5,
      population_estimate_complete_zcta: row.population_estimate_complete_zcta,
      network_status: row.network_status,
      origin_snap_status: row.origin_snap_status,
      nearest_facility_id: row.nearest_facility_id,
      nearest_facility_class: row.nearest_facility_class,
      nearest_network_path_distance_m: row.nearest_network_path_distance_m,
      cumulative_facility_opportunities_within_m: row.cumulative_facility_opportunities_within_m,
      hansen_count_potential_by_decay_scale_m: row.hansen_count_potential_by_decay_scale_m,
    })),
  };
}

const data = {
  schema_version: results.schema_version,
  engine_version: results.engine_version,
  run_id: results.run_id,
  generated_utc: results.generated_utc,
  study_area: results.study_area,
  method_settings: results.method_settings,
  measure_support: results.measure_support,
  facility_scenarios: scenarios,
};
const dataBytes = Buffer.from(stableStringify(data));
const expectedPublicFiles = ['data.json', 'advanced_report.md', 'provenance_manifest.json', 'integration_manifest.json'];
await mkdir(publicDirectory, { recursive: true });
for (const filename of expectedPublicFiles) {
  try {
    await readFile(resolve(publicDirectory, filename));
    throw new Error(`Refusing to overwrite existing frontend research artifact ${filename}.`);
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
}

await writeFile(resolve(publicDirectory, 'data.json'), dataBytes, { flag: 'wx' });
await copyFile(sourceReportPath, resolve(publicDirectory, 'advanced_report.md'), fsConstants.COPYFILE_EXCL);
await copyFile(sourceProvenancePath, resolve(publicDirectory, 'provenance_manifest.json'), fsConstants.COPYFILE_EXCL);
const integrationManifest = {
  schema_version: 1,
  source_run_id: runId,
  source_files: {
    advanced_results_json_sha256: hash(sourceResultsBytes),
    provenance_manifest_sha256: hash(sourceProvenanceBytes),
    advanced_report_sha256: hash(sourceReportBytes),
  },
  derived_data_sha256: hash(dataBytes),
  derivation_script: 'frontend/scripts/prepare-engine-v3-research.mjs',
  omitted_source_artifacts: ['pairwise network-cost matrices', 'network edges and graph files'],
  public_artifacts: {
    data_json_sha256: hash(dataBytes),
    report_sha256: hash(sourceReportBytes),
    provenance_sha256: hash(sourceProvenanceBytes),
  },
};
await writeFile(resolve(publicDirectory, 'integration_manifest.json'), Buffer.from(stableStringify(integrationManifest)), { flag: 'wx' });
console.log(`Prepared isolated Engine v3 frontend data for ${runId}`);

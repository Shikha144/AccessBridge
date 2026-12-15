import { createHash } from 'node:crypto';
import { copyFile, mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptPath = fileURLToPath(import.meta.url);
const frontendRoot = resolve(dirname(scriptPath), '..');
const repositoryRoot = resolve(frontendRoot, '..');
const prototypeOutputs = resolve(repositoryRoot, 'research', 'network_accessibility_prototype', 'outputs', 'lucas_county');
const [spatialRunId, fairmlRunId, healthPredictRunId, outputDirectory = 'research-methods-v2'] = process.argv.slice(2);
if (!/^[a-z0-9-]+$/.test(outputDirectory)) throw new Error('Output directory must be a simple lowercase name.');
const runIds = {
  spatial: spatialRunId,
  fairml: fairmlRunId,
  healthpredict: healthPredictRunId,
};
const patterns = {
  spatial: /^lucas-spatial-statistics-v1\.0\.0-[a-f0-9]{20}$/,
  fairml: /^lucas-fairml-assessment-v1\.0\.0-[a-f0-9]{20}$/,
  healthpredict: /^lucas-healthpredict-readiness-v1\.0\.0-[a-f0-9]{20}$/,
};
for (const [module, runId] of Object.entries(runIds)) {
  if (!runId || !patterns[module].test(runId)) throw new Error(`Pass the exact ${module} run ID.`);
}

const specifications = {
  spatial: {
    directory: 'spatial_statistics',
    results: 'spatial_statistics.json',
    report: 'spatial_statistics_report.md',
  },
  fairml: {
    directory: 'fairml',
    results: 'fairml_assessment.json',
    report: 'fairml_report.md',
  },
  healthpredict: {
    directory: 'healthpredict',
    results: 'healthpredict_readiness.json',
    report: 'healthpredict_report.md',
  },
};
const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');
const stableStringify = (value) => `${JSON.stringify(value, null, 2)}\n`;
const publicDirectory = resolve(frontendRoot, 'public', outputDirectory);
await mkdir(publicDirectory, { recursive: true });

const sourceFiles = {};
const outputFiles = {};
for (const [module, spec] of Object.entries(specifications)) {
  const runDirectory = resolve(prototypeOutputs, spec.directory, runIds[module]);
  const resultPath = resolve(runDirectory, spec.results);
  const reportPath = resolve(runDirectory, spec.report);
  const provenancePath = resolve(runDirectory, 'provenance_manifest.json');
  const [resultsBytes, reportBytes, provenanceBytes] = await Promise.all([
    readFile(resultPath),
    readFile(reportPath),
    readFile(provenancePath),
  ]);
  const result = JSON.parse(resultsBytes);
  const provenance = JSON.parse(provenanceBytes);
  if (result.run_id !== runIds[module] || provenance.run_id !== runIds[module]) {
    throw new Error(`${module} result or provenance run ID mismatch.`);
  }
  const listedHash = provenance.output_checksums?.[spec.results]
    ?? provenance.result_sha256;
  const expectedHash = typeof listedHash === 'string' ? listedHash : listedHash?.sha256;
  if (expectedHash !== sha256(resultsBytes)) throw new Error(`${module} result checksum mismatch.`);
  const expectedReportHash = provenance.output_checksums?.[spec.report]
    ?? provenance.report_sha256;
  const reportHash = typeof expectedReportHash === 'string'
    ? expectedReportHash
    : expectedReportHash?.sha256;
  if (reportHash !== sha256(reportBytes)) throw new Error(`${module} report checksum mismatch.`);
  const publicResultName = `${module}.json`;
  const publicReportName = `${module}_report.md`;
  sourceFiles[module] = {
    run_id: runIds[module],
    results_sha256: sha256(resultsBytes),
    report_sha256: sha256(reportBytes),
  };
  outputFiles[publicResultName] = resultsBytes;
  outputFiles[publicReportName] = reportBytes;
}

for (const filename of [...Object.keys(outputFiles), 'integration_manifest.json']) {
  try {
    await readFile(resolve(publicDirectory, filename));
    throw new Error(`Refusing to overwrite existing research-method artifact ${filename}.`);
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
}

for (const [filename, bytes] of Object.entries(outputFiles)) {
  await writeFile(resolve(publicDirectory, filename), bytes, { flag: 'wx' });
}
const manifest = {
  schema_version: 1,
  modules: sourceFiles,
  public_artifacts: Object.fromEntries(
    Object.entries(outputFiles).map(([name, bytes]) => [name, sha256(bytes)]),
  ),
  preparation_script: 'frontend/scripts/prepare-research-methods.mjs',
  omitted_data: ['source HRSA/ACS/CDC files', 'network graph and pairwise cost matrices'],
};
await writeFile(
  resolve(publicDirectory, 'integration_manifest.json'),
  Buffer.from(stableStringify(manifest)),
  { flag: 'wx' },
);
console.log(`Prepared static research-method dashboard data: ${Object.values(runIds).join(', ')}`);

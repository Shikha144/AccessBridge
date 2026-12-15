import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { parseEngineV3ResearchData } from './engineV3Research';

const readJson = (relativePath: string): unknown =>
  JSON.parse(readFileSync(new URL(relativePath, import.meta.url), 'utf8')) as unknown;
const source = readJson('../../public/research-engine-v3/data.json') as Record<string, unknown>;
const geometry = readJson('../../public/ohio-research/study_areas.geojson') as {
  features: Array<{ properties: { county_fips: string; zcta5: string } }>;
};
const zctas = geometry.features
  .filter((feature) => String(feature.properties.county_fips) === '39095')
  .map((feature) => feature.properties.zcta5);

describe('Engine v3 research data', () => {
  it('loads all scenario results and joins them to the existing 26 ZCTA identifiers', () => {
    const data = parseEngineV3ResearchData(source, zctas);
    expect(data.run_id).toBe('lucas-engine-v3.0.0-8442eab708d441ebbc11');
    expect(data.facility_scenarios.all_classes.origin_results.size).toBe(26);
    expect(data.facility_scenarios.all_classes.origin_results.get('43547')?.zcta5).toBe('43547');
    expect(data.measure_support.travel_time).toMatchObject({ status: 'unsupported' });
  });

  it('rejects invalid run identity and missing ZCTA scenario results', () => {
    expect(() => parseEngineV3ResearchData({ ...source, run_id: 'unexpected-run' }, zctas))
      .toThrow(/run ID is invalid/);
    const scenarios = source.facility_scenarios as Record<string, Record<string, unknown>>;
    const invalidScenario = {
      ...scenarios.all_classes,
      origin_results: (scenarios.all_classes.origin_results as unknown[]).slice(1),
    };
    expect(() => parseEngineV3ResearchData({
      ...source,
      facility_scenarios: { ...scenarios, all_classes: invalidScenario },
    }, zctas)).toThrow(/one result for every study ZCTA/);
  });

  it('rejects invalid distances but preserves null distance and missing facility metadata', () => {
    const scenarios = source.facility_scenarios as Record<string, Record<string, unknown>>;
    const rows = [...scenarios.all_classes.origin_results as Record<string, unknown>[]];
    rows[0] = {
      ...rows[0],
      nearest_network_path_distance_m: null,
      nearest_facility_id: null,
      nearest_facility_class: null,
    };
    const validData = parseEngineV3ResearchData({
      ...source,
      facility_scenarios: {
        ...scenarios,
        all_classes: { ...scenarios.all_classes, origin_results: rows },
      },
    }, zctas);
    expect(validData.facility_scenarios.all_classes.origin_results.get(String(rows[0].zcta5)))
      .toMatchObject({
        nearest_network_path_distance_m: null,
        nearest_facility_id: null,
        nearest_facility_class: null,
      });

    rows[0] = { ...rows[0], nearest_network_path_distance_m: -1 };
    expect(() => parseEngineV3ResearchData({
      ...source,
      facility_scenarios: {
        ...scenarios,
        all_classes: { ...scenarios.all_classes, origin_results: rows },
      },
    }, zctas)).toThrow(/finite non-negative number/);
  });
});

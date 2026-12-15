import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import {
  ENGINE_V2_DATA_PATH,
  ENGINE_V2_GEOMETRY_PATH,
  ENGINE_V2_RUN_ID,
  loadEngineV2ResearchData,
  parseEngineV2ResearchBundle,
  selectedEngineV2Rows,
} from './engineV2Research';

const readPublicJson = (relativePath: string): unknown =>
  JSON.parse(readFileSync(new URL(relativePath, import.meta.url), 'utf8')) as unknown;
const sourceData = readPublicJson('../../public/research-engine-v2/data.json') as Record<string, unknown>;
const geometry = readPublicJson('../../public/ohio-research/study_areas.geojson');

describe('Engine v2 research data', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('loads the immutable Lucas County run and matches each scenario to the existing 26 ZCTA geometries', () => {
    const data = parseEngineV2ResearchBundle(sourceData, geometry);
    expect(data.run_id).toBe(ENGINE_V2_RUN_ID);
    expect(data.features.features).toHaveLength(26);
    expect(data.scenarios.all_classes.rows.size).toBe(26);
    expect(data.scenarios.all_classes.rows.get('43547')?.network_nearest_facility_id).toBeTruthy();
    expect(data.scenarios.all_classes.rows.get('43547')?.zcta5).toBe('43547');
  });

  it('switches scenario records without changing the ZCTA geography', () => {
    const data = parseEngineV2ResearchBundle(sourceData, geometry);
    const allClasses = selectedEngineV2Rows(data, 'all_classes').get('43604');
    const permanentOnly = selectedEngineV2Rows(data, 'permanent_only').get('43604');
    expect(data.scenarios.all_classes.eligible_facility_count).toBe(41);
    expect(data.scenarios.without_mobile.eligible_facility_count).toBe(27);
    expect(data.scenarios.permanent_only.eligible_facility_count).toBe(17);
    expect(data.features.features).toHaveLength(26);
    expect(allClasses?.zcta5).toBe(permanentOnly?.zcta5);
  });

  it('loads only the compact research data and existing study-area geometry', async () => {
    const bodies = [sourceData, geometry];
    const fetchMock = vi.fn(async (_url: string) => ({
      ok: true,
      status: 200,
      json: async () => bodies.shift(),
    }));
    vi.stubGlobal('fetch', fetchMock);
    await loadEngineV2ResearchData();
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      ENGINE_V2_DATA_PATH,
      ENGINE_V2_GEOMETRY_PATH,
    ]);
  });

  it('fails with an explicit error when the new research artifact is missing', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 404, json: async () => null })));
    await expect(loadEngineV2ResearchData()).rejects.toThrow(/HTTP 404/);
  });

  it('rejects malformed schemas, a wrong run ID, invalid distances, and unmatched ZCTAs', () => {
    expect(() => parseEngineV2ResearchBundle(null, geometry)).toThrow(/must be an object/);
    expect(() => parseEngineV2ResearchBundle({ ...sourceData, run_id: 'other-run' }, geometry)).toThrow(/run ID/);
    const malformed = structuredClone(sourceData) as {
      scenarios: { all_classes: { rows: Array<Record<string, unknown>> } };
    };
    malformed.scenarios.all_classes.rows[0].network_path_distance_m = -1;
    expect(() => parseEngineV2ResearchBundle(malformed, geometry)).toThrow(/finite non-negative number/);
    const unmatched = structuredClone(sourceData) as {
      scenarios: { all_classes: { rows: Array<Record<string, unknown>> } };
    };
    unmatched.scenarios.all_classes.rows[0].zcta5 = '99999';
    expect(() => parseEngineV2ResearchBundle(unmatched, geometry)).toThrow(/unmatched ZCTA/);
  });

  it('preserves missing distance and facility metadata as unavailable instead of inventing values', () => {
    const missing = structuredClone(sourceData) as {
      scenarios: { all_classes: { rows: Array<Record<string, unknown>> } };
    };
    missing.scenarios.all_classes.rows[0].network_path_distance_m = null;
    missing.scenarios.all_classes.rows[0].network_nearest_facility_id = null;
    missing.scenarios.all_classes.rows[0].network_nearest_facility_location_type = null;
    const data = parseEngineV2ResearchBundle(missing, geometry);
    const firstId = String(missing.scenarios.all_classes.rows[0].zcta5);
    expect(data.scenarios.all_classes.rows.get(firstId)?.network_path_distance_m).toBeNull();
    expect(data.scenarios.all_classes.rows.get(firstId)?.network_nearest_facility_id).toBeNull();
    expect(data.scenarios.all_classes.rows.get(firstId)?.network_nearest_facility_location_type).toBeNull();
  });

  it('requires all documented ZCTA interpretation warnings', () => {
    const missingWarning = structuredClone(sourceData) as { warnings: Record<string, unknown> };
    delete missingWarning.warnings['43620'];
    expect(() => parseEngineV2ResearchBundle(missingWarning, geometry)).toThrow(/Warning for ZCTA 43620/);
    const data = parseEngineV2ResearchBundle(sourceData, geometry);
    expect(data.warnings['43547']).toMatch(/56\.0%/);
    expect(data.warnings['43620']).toMatch(/denominator is 14\.78 m/);
    expect(data.warnings['43412']).toMatch(/805\.9 m/);
  });
});

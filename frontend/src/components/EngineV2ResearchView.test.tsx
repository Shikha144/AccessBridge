import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import type { ReactNode } from 'react';
import EngineV2ResearchView from './EngineV2ResearchView';

vi.mock('react-map-gl/maplibre', async () => {
  const React = await import('react');
  return {
    Map: ({ children }: { children: ReactNode }) =>
      React.createElement('div', { 'aria-label': 'Interactive Lucas County ZCTA network-distance map' }, children),
    Layer: () => null,
    NavigationControl: () => null,
    Source: ({ children }: { children: ReactNode }) => React.createElement(React.Fragment, null, children),
  };
});

const readJson = (relativePath: string): unknown =>
  JSON.parse(readFileSync(new URL(relativePath, import.meta.url), 'utf8')) as unknown;
const bodies = [
  readJson('../../public/research-engine-v2/data.json'),
  readJson('../../public/ohio-research/study_areas.geojson'),
];

function advancedResults(zctas: string[]) {
  const scenarios = Object.fromEntries(['all_classes', 'without_mobile', 'permanent_only'].map((scenarioId, index) => {
    const originResults = zctas.map((zcta5) => ({
      zcta5,
      population_estimate_complete_zcta: 100,
      network_status: 'reachable_to_at_least_one_facility',
      origin_snap_status: 'snapped',
      nearest_facility_id: zcta5 === '43547' ? null : 'FAC-1',
      nearest_facility_class: zcta5 === '43547' ? null : 'Permanent',
      nearest_network_path_distance_m: zcta5 === '43547' ? null : 1000 + index * 100,
      cumulative_facility_opportunities_within_m: { '2500': 1 + index, '5000': 3 - index, '10000': 4 - index },
      hansen_count_potential_by_decay_scale_m: { '2500': 0.8, '5000': 1.4, '10000': 2.2 },
    }));
    return [scenarioId, {
      label: scenarioId,
      eligible_facility_count: 3 - index,
      eligible_facility_counts_by_type: { Permanent: 1, Seasonal: 1, Mobile: 1 },
      summary: {
        population_weighted_facility_opportunities_within_m: { '2500': 1, '5000': 2, '10000': 3 },
        population_weighted_hansen_count_potential: { '2500': 0.8, '5000': 1.4, '10000': 2.2 },
        population_with_zero_facility_opportunities_within_m: {
          '2500': { population_estimate: 0, population_pct: 0, zcta_count: 0, interpretation: 'Exploratory distance gap; not an underserved classification.' },
        },
      },
      routing_diagnostics: {
        origin_snap_failures: 0,
        origin_snapped_but_unreachable: 0,
        origin_reachable: 26,
        facility_snap_failures: 0,
        failed_facility_ids: [],
      },
      origin_results: originResults,
    }];
  }));
  return {
    schema_version: 1,
    engine_version: '3.0.0',
    run_id: 'lucas-engine-v3.0.0-1234567890abcdef1234',
    generated_utc: '2026-12-16T00:00:00Z',
    study_area: {
      name: 'Lucas County, Ohio',
      county_fips: '39095',
      zcta_count: 26,
      population_estimate_sum_complete_zctas: 424963,
      population_description: 'Complete-ZCTA population, not county population.',
    },
    method_settings: {
      mode: 'driving',
      network_cost: 'Directed OSM edge length in meters',
      network_cost_cutoff_m: 100000,
      opportunity_cutoffs_m: [2500, 5000, 10000],
      hansen_exponential_decay_scales_m: [2500, 5000, 10000],
      facility_opportunity_weight: 'One per facility record.',
      population_weight: 'Complete-ZCTA ACS estimates.',
    },
    measure_support: { travel_time: { status: 'unsupported', reason: 'No validated speeds.' } },
    facility_scenarios: scenarios,
  };
}

describe('EngineV2ResearchView', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('presents the precomputed run, permits scenario switching, and shows distance details and ZCTA warnings', async () => {
    let requestIndex = 0;
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => bodies[requestIndex++],
    }));
    vi.stubGlobal('fetch', fetchMock);
    render(<EngineV2ResearchView onBack={() => {}} />);

    expect(await screen.findByText(/lucas-engine-v2\.0\.0-e02baa2c0932b3123236/)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(screen.getByLabelText('Interactive Lucas County ZCTA network-distance map')).toBeTruthy();
    expect(screen.getByRole('heading', { name: /ZCTA 43547: Geography and distance caution/ })).toBeTruthy();
    expect(screen.getByText(/sum of 2023 ACS 5-year population estimates/)).toBeTruthy();
    expect(screen.getByText(/No 2SFCA\/E2SFCA/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText('Facility inclusion scenario'), { target: { value: 'permanent_only' } });
    expect(screen.getByText(/17 facilities: 17 Permanent, 0 Seasonal, 0 Mobile/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Inspect ZCTA'), { target: { value: '43620' } });
    expect(screen.getByRole('heading', { name: /ZCTA 43620: Unstable distance ratio/ })).toBeTruthy();
    expect(screen.getByText(/straight-line denominator is very small/i)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Inspect ZCTA'), { target: { value: '43412' } });
    expect(screen.getByRole('heading', { name: /ZCTA 43412: Unverified connector/ })).toBeTruthy();
    expect(screen.getByText(/805\.9 m/)).toBeTruthy();
  });

  it('loads Engine v3 only on request and switches its metrics with the existing scenario control', async () => {
    const geometry = bodies[1] as { features: Array<{ properties: { county_fips: string; zcta5: string } }> };
    const zctas = geometry.features
      .filter((feature) => feature.properties.county_fips === '39095')
      .map((feature) => feature.properties.zcta5);
    const responses = [bodies[0], bodies[1], advancedResults(zctas)];
    let requestIndex = 0;
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => responses[requestIndex++],
    }));
    vi.stubGlobal('fetch', fetchMock);
    render(<EngineV2ResearchView onBack={() => {}} />);

    await screen.findByText(/lucas-engine-v2\.0\.0-e02baa2c0932b3123236/);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: 'Load Engine v3 results' }));

    expect(await screen.findByText(/lucas-engine-v3\.0\.0-1234567890abcdef1234/)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const measures = screen.getByLabelText('Engine v3 expanded accessibility measures');
    expect(measures.textContent).toContain('Facility records within 5.0 km: 3');
    expect(measures.textContent).toContain('Nearest facility: Not available · Class unavailable');
    expect(screen.getByRole('option', { name: 'Engine v3 nearest network distance (m)' })).toBeTruthy();
    expect(screen.getByLabelText('Legend for network path distance')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('Facility inclusion scenario'), { target: { value: 'permanent_only' } });
    expect(measures.textContent).toContain('Facility records within 5.0 km: 1');
    expect(screen.getByText(/not provider capacity, travel time, or verified healthcare access/i)).toBeTruthy();
  });

  it('shows an explicit research-only error instead of falling back to default map data', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: false,
      status: 404,
      json: async () => null,
    })));
    render(<EngineV2ResearchView onBack={() => {}} />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText(/Engine v2 research data could not be loaded/)).toBeTruthy();
    await waitFor(() => expect(screen.queryByLabelText('Interactive Lucas County ZCTA network-distance map')).toBeNull());
  });
});

import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import AccessBridgeApp from './AccessBridgeApp';
import { parseResearchBundle, type ResearchLoadedData } from '../lib/researchData';
import * as research from '../lib/researchData';
import * as assistantApi from '../lib/assistantApi';

vi.mock('./AccessBridgeMap', () => ({ default: () => <div aria-label="map mock" /> }));
vi.mock('../components/ResearchDashboard', () => ({
  default: ({ section, onNetworkAccessibility, onResearchMethods }: { section: string; onNetworkAccessibility?: () => void; onResearchMethods?: () => void }) => (
    <div>
      <h2>{section === 'insights' ? 'Research insights · Phase 2 analysis' : 'Research overview'}</h2>
      {section === 'insights' && onNetworkAccessibility && (
        <button onClick={onNetworkAccessibility}>Network accessibility · Engine v2</button>
      )}
      {section === 'insights' && onResearchMethods && (
        <button onClick={onResearchMethods}>Spatial statistics &amp; Health equity</button>
      )}
    </div>
  ),
}));
vi.mock('../components/EngineV2ResearchView', () => ({
  default: ({ onBack, backLabel }: { onBack: () => void; backLabel?: string }) => (
    <main>
      <h2>Engine v2 network accessibility view</h2>
      <button onClick={onBack}>{backLabel}</button>
    </main>
  ),
}));
vi.mock('../components/ResearchMethodsView', () => ({
  default: ({ onBack }: { onBack: () => void }) => (
    <main>
      <h2>Spatial statistics and health equity</h2>
      <button onClick={onBack}>Back to Research insights</button>
    </main>
  ),
}));

const readJson = (relativePath: string): unknown =>
  JSON.parse(readFileSync(new URL(relativePath, import.meta.url), 'utf8')) as unknown;
const publishedResearchData = parseResearchBundle(
  readJson('../../public/ohio-research/metrics.json'),
  readJson('../../public/ohio-research/study_areas.geojson'),
  readJson('../../public/ohio-research/manifest.json'),
);

describe('independent Ohio application entry', () => {
  it('loads only the published Lucas County bundle and renders indicator controls', async () => {
    const feature = { type: 'Feature' as const, properties: { zcta5: '43547', county_name: 'Lucas' }, geometry: { type: 'Polygon' as const, coordinates: [[[-83,41],[-82,41],[-82,42],[-83,41]]] } };
    const row = { zcta5: '43547', county_name: 'Lucas', centroid_lat: 41.6, centroid_lon: -83.6, diabetes_pct: 12, high_blood_pressure_pct: 30, depression_pct: 20, foodinsecu_pct: 10, median_household_income_usd: null, poverty_rate_pct: 14, no_vehicle_household_rate_pct: 8, insured_population_count: 900, uninsured_population_count: 100, insured_population_pct: 90, uninsured_population_pct: 10, nearest_hrsa_center_km: 2.552, health_need_score: 70, social_disadvantage_score: null, healthcare_access_barrier_score: 50, exploratory_composite_score: null };
    const loaded = { areas: new Map([['43547', row]]), overview: { type: 'FeatureCollection' as const, features: [feature] }, centroids: new Map([['43547', [-83.6, 41.6] as [number, number]]]), bounds: [[-83, 41], [-82, 42]] as [[number, number],[number, number]], manifest: { study: { name: 'Lucas', county_fips: '39095', zcta_geography: '2020 Census ZCTAs' }, sources: {}, row_count: 1, generated_utc: '2026-10-27T00:00:00Z', missingness: {}, composite: { formula: '', interpretation: '', complete_composites: 0, score_range: [null, null] } } } as unknown as research.ResearchLoadedData;
    vi.spyOn(research, 'loadResearchData').mockResolvedValue(loaded);
    render(<AccessBridgeApp />);
    await screen.findByRole('button', { name: 'Explore map' });
    fireEvent.click(screen.getByRole('button', { name: 'Explore map' }));
    await waitFor(() => expect(screen.getByText('Area details')).toBeTruthy());
    fireEvent.change(screen.getByLabelText('Map indicator'), { target: { value: 'nearest_hrsa_center_km' } });
    fireEvent.change(screen.getByLabelText('Find ZCTA'), { target: { value: '43547' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find' }));
    expect(screen.getByText('ZCTA 43547')).toBeTruthy();
    const detailRows = screen.getByLabelText('Ohio research controls').querySelectorAll('.area-details dd');
    expect(detailRows[4]?.textContent).toBe('Not available');
    expect(screen.getByText('1.59 mi')).toBeTruthy();
  });

  it('opens Engine v2 from Research insights and returns to Phase 2 insights without adding a nav tab', async () => {
    vi.spyOn(research, 'loadResearchData').mockResolvedValue(publishedResearchData as ResearchLoadedData);
    render(<AccessBridgeApp />);

    const nav = await screen.findByRole('navigation', { name: 'Research sections' });
    expect(nav.querySelectorAll('button')).toHaveLength(4);
    fireEvent.click(screen.getByRole('button', { name: 'Research insights' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Network accessibility · Engine v2' }));

    expect(await screen.findByRole('heading', { name: 'Engine v2 network accessibility view' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Back to Research insights' }));
    expect(await screen.findByRole('heading', { name: 'Research insights · Phase 2 analysis' })).toBeTruthy();
  });

  it('opens research methods from Research insights without adding a top-level navigation item', async () => {
    vi.spyOn(research, 'loadResearchData').mockResolvedValue(publishedResearchData as ResearchLoadedData);
    render(<AccessBridgeApp />);

    const nav = await screen.findByRole('navigation', { name: 'Research sections' });
    expect(nav.querySelectorAll('button')).toHaveLength(4);
    fireEvent.click(screen.getByRole('button', { name: 'Research insights' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Spatial statistics & Health equity' }));

    expect(await screen.findByRole('heading', { name: 'Spatial statistics and health equity' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Back to Research insights' }));
    expect(await screen.findByRole('heading', { name: 'Research insights · Phase 2 analysis' })).toBeTruthy();
  });

  it('opens the AI Assistant as a separate section while keeping the map route available', async () => {
    vi.spyOn(research, 'loadResearchData').mockResolvedValue(publishedResearchData as ResearchLoadedData);
    render(<AccessBridgeApp />);

    const nav = await screen.findByRole('navigation', { name: 'Research sections' });
    expect(nav.querySelectorAll('button')).toHaveLength(4);
    fireEvent.click(screen.getByRole('button', { name: 'AI Assistant' }));

    expect(await screen.findByRole('heading', { name: 'AI Research Assistant' })).toBeTruthy();
    expect(screen.queryByLabelText('map mock')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Explore map' }));
    expect(await screen.findByLabelText('map mock')).toBeTruthy();
  });

  it('selects an assistant ZCTA in the existing Explore map', async () => {
    vi.spyOn(research, 'loadResearchData').mockResolvedValue(publishedResearchData as ResearchLoadedData);
    vi.spyOn(assistantApi, 'askResearchAssistant').mockResolvedValue({
      explanation: 'The computed results compare the two study areas.',
      supporting_data: [],
      documented_evidence: [],
      computed_results: [],
      ai_interpretation: 'The computed results compare the two study areas.',
      source_references: [],
      zcta_ids: ['43620'],
      facility_ids: [],
      disclaimer: 'Exploratory area-level results.',
    });
    render(<AccessBridgeApp />);

    fireEvent.click(await screen.findByRole('button', { name: 'AI Assistant' }));
    fireEvent.change(await screen.findByLabelText('Research question'), { target: { value: 'Explain results in 43620.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ask AccessBridge' }));
    fireEvent.click(await screen.findByRole('button', { name: '43620' }));

    expect(await screen.findByRole('button', { name: 'Explore map' })).toBeTruthy();
    expect(await screen.findByRole('heading', { name: 'ZCTA 43620' })).toBeTruthy();
    expect(screen.getByLabelText('map mock')).toBeTruthy();
  });
});

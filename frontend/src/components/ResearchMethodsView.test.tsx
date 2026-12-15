import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import ResearchMethodsView from './ResearchMethodsView';

const readJson = (relativePath: string): unknown =>
  JSON.parse(readFileSync(new URL(relativePath, import.meta.url), 'utf8')) as unknown;
const bodies = {
  '/research-methods-v2/spatial.json': readJson('../../public/research-methods-v2/spatial.json'),
  '/research-methods-v2/fairml.json': readJson('../../public/research-methods-v2/fairml.json'),
  '/research-methods-v2/healthpredict.json': readJson('../../public/research-methods-v2/healthpredict.json'),
};

function installFetch(responses: Record<string, unknown> = bodies) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const body = responses[String(input)];
    return {
      ok: body !== undefined,
      status: body === undefined ? 404 : 200,
      json: async () => body,
    };
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('ResearchMethodsView', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('loads the versioned spatial results and exposes LISA, Gi*, Gini, equity, and regression results', async () => {
    const fetchMock = installFetch();
    render(<ResearchMethodsView onBack={() => {}} />);

    expect(await screen.findByText(/lucas-spatial-statistics-v1\.0\.0-fdca137c2a6f2a8f20fc/)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(screen.getByText('Global & local spatial patterns')).toBeTruthy();
    expect(screen.getByText('0.655')).toBeTruthy();
    expect(screen.getByText(/26 analytical units/)).toBeTruthy();
    expect(screen.getByRole('row', { name: /43547/ })).toBeTruthy();

    fireEvent.change(screen.getByLabelText('Indicator for local cluster inspection'), { target: { value: 'poverty_rate_pct' } });
    expect(screen.getByText(/Global Moran’s I:/)).toBeTruthy();
  });

  it('shows data insufficiency and reusable methods rather than fabricated FairML or prediction metrics', async () => {
    installFetch();
    render(<ResearchMethodsView onBack={() => {}} />);
    await screen.findByText(/Global & local spatial patterns/);

    fireEvent.click(screen.getByRole('tab', { name: 'FairML explainability' }));
    expect(screen.getByText(/no validated individual-level labels/)).toBeTruthy();
    expect(screen.getByText(/Cross-validated permutation feature importance/)).toBeTruthy();
    expect(screen.getByText(/No fabricated model metrics/)).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'HealthPredict' }));
    expect(screen.getByText(/do not provide longitudinal outcome observations/)).toBeTruthy();
    expect(screen.getByText(/repeated outcome measurements at a regular cadence/)).toBeTruthy();
  });

  it('reports missing and invalid research artifacts without hiding errors', async () => {
    installFetch({});
    const missing = render(<ResearchMethodsView onBack={() => {}} />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    missing.unmount();

    installFetch({
      ...bodies,
      '/research-methods-v2/spatial.json': { schema_version: 1, run_id: 'wrong-run', n_zctas: 26 },
    });
    const invalidIdentity = render(<ResearchMethodsView onBack={() => {}} />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toMatch(/schema or Lucas County run identity is invalid/);
    invalidIdentity.unmount();

    const spatial = bodies['/research-methods-v2/spatial.json'] as Record<string, unknown>;
    const associations = spatial.indicator_associations as Record<string, unknown>;
    const diabetes = associations.diabetes_pct as Record<string, unknown>;
    installFetch({
      ...bodies,
      '/research-methods-v2/spatial.json': {
        ...spatial,
        indicator_associations: {
          ...associations,
          diabetes_pct: { ...diabetes, global_moran_i: 'invalid' },
        },
      },
    });
    render(<ResearchMethodsView onBack={() => {}} />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toMatch(/Invalid spatial statistics for diabetes_pct/);
  });

  it('shows unavailable values explicitly and returns to Research insights', async () => {
    const spatial = bodies['/research-methods-v2/spatial.json'] as Record<string, unknown>;
    const equity = spatial.equity as Record<string, unknown>;
    const updated = {
      ...spatial,
      equity: { ...equity, gini_coefficient_facility_opportunities_5km: null },
    };
    installFetch({ ...bodies, '/research-methods-v2/spatial.json': updated });
    const onBack = vi.fn();
    render(<ResearchMethodsView onBack={onBack} />);

    await screen.findByText(/lucas-spatial-statistics-v1\.0\.0/);
    expect(screen.getByText('Not available')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '← Back to Research insights' }));
    expect(onBack).toHaveBeenCalledOnce();
  });
});

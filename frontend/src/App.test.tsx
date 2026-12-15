import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import App from './App';
import { useStore } from './store';
import { COMPOSITE_METRIC } from './lib/types';

vi.mock('./components/MapView', () => ({ default: () => <div aria-label="default map" /> }));
vi.mock('./components/TopControls', () => ({ default: () => null }));
vi.mock('./components/SearchBox', () => ({ default: () => null }));
vi.mock('./components/SiteCredits', () => ({ default: () => null }));

describe('Engine v2 default-view isolation', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('keeps Engine v2 navigation and research assets inactive in the default demo view', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    useStore.setState({
      status: 'ready',
      error: null,
      load: vi.fn(),
      selectedZcta: null,
      compareZctas: [],
      showWeights: false,
      showMethodology: false,
      toggleMethodology: vi.fn(),
      metric: COMPOSITE_METRIC,
      rankOrder: 'desc',
      dataMode: 'demo',
      setDataMode: vi.fn(),
      researchLoadStatus: 'idle',
      researchModeError: null,
      researchData: null,
    });

    render(<App />);

    expect(screen.getByText('AccessBridge · Demo')).toBeTruthy();
    expect(await screen.findByLabelText('default map')).toBeTruthy();
    expect(screen.queryByRole('navigation', { name: 'Research sections' })).toBeNull();
    expect(fetchMock.mock.calls.flat().some((url) => String(url).includes('/research-engine-v2/'))).toBe(false);
  });
});

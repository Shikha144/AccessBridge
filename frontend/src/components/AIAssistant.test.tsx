import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AIAssistant from './AIAssistant';
import * as api from '../lib/assistantApi';

vi.mock('../lib/assistantApi', () => ({
  askResearchAssistant: vi.fn(),
}));

describe('AI Research Assistant', () => {
  beforeEach(() => vi.clearAllMocks());

  it('sends a question with selected ZCTA context and renders evidence and the disclaimer', async () => {
    vi.mocked(api.askResearchAssistant).mockResolvedValue({
      explanation: 'The available data show different poverty estimates.',
      supporting_data: [{
        tool: 'compare_zctas',
        arguments: { zcta5s: ['43547', '43620'] },
        data: { areas: [{ zcta5: '43547' }, { zcta5: '43620' }] },
        source_references: [],
      }],
      documented_evidence: [{ source: 'docs/methodology.md', excerpt: 'Midrank percentiles are used.' }],
      computed_results: [{
        tool: 'compare_zctas', arguments: { zcta5s: ['43547', '43620'] }, data: { areas: [] }, source_references: [],
      }],
      ai_interpretation: 'The available data show different poverty estimates.',
      source_references: [{ label: 'ACS data', url: 'https://data.census.gov' }],
      zcta_ids: ['43547', '43620'],
      facility_ids: ['BPS-H80-1'],
      disclaimer: 'Area-level exploratory data; not clinical advice.',
    });

    const onSelectZcta = vi.fn(() => true);
    render(<AIAssistant initialZctaIds={['43547']} onSelectZcta={onSelectZcta} />);
    fireEvent.change(screen.getByLabelText('Research question'), {
      target: { value: 'Compare poverty in these areas.' },
    });
    fireEvent.change(screen.getByLabelText('ZCTA context (optional, up to 5)'), {
      target: { value: '43547, 43620' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Ask AccessBridge' }));

    expect(await screen.findByText('The available data show different poverty estimates.')).toBeTruthy();
    expect(api.askResearchAssistant).toHaveBeenCalledWith(
      'Compare poverty in these areas.',
      ['43547', '43620'],
    );
    expect(screen.getByText(/BPS-H80-1/)).toBeTruthy();
    expect(screen.getByText('Area-level exploratory data; not clinical advice.')).toBeTruthy();
    expect(screen.getByText('compare zctas')).toBeTruthy();
    expect(screen.getByText('Midrank percentiles are used.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '43547' }));
    expect(onSelectZcta).toHaveBeenCalledWith('43547');
  });

  it('surfaces service errors and validates the ZCTA context', async () => {
    render(<AIAssistant />);
    fireEvent.change(screen.getByLabelText('Research question'), {
      target: { value: 'Show area results.' },
    });
    fireEvent.change(screen.getByLabelText('ZCTA context (optional, up to 5)'), {
      target: { value: '12ab3' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Ask AccessBridge' }));
    expect((await screen.findByRole('alert')).textContent).toContain('up to five comma-separated five-digit ZCTAs');
    expect(api.askResearchAssistant).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('ZCTA context (optional, up to 5)'), {
      target: { value: '' },
    });
    vi.mocked(api.askResearchAssistant).mockRejectedValue(new Error('OpenAI API unavailable.'));
    fireEvent.click(screen.getByRole('button', { name: 'Ask AccessBridge' }));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('OpenAI API unavailable.'));
  });

  it('labels externally retrieved evidence and its retrieval limitation', async () => {
    vi.mocked(api.askResearchAssistant).mockResolvedValue({
      explanation: 'An external estimate is available with different methods and vintage.',
      supporting_data: [],
      documented_evidence: [{
        source: 'CDC PLACES 2025', excerpt: 'Model-based estimate.', origin: 'external',
        publisher: 'Centers for Disease Control and Prevention', url: 'https://data.cdc.gov/example',
        dataset_vintage: '2025 release', limitations: 'Not an AccessBridge calculation.',
      }],
      computed_results: [],
      ai_interpretation: 'Not applicable.',
      source_references: [],
      zcta_ids: [],
      facility_ids: [],
      disclaimer: 'Exploratory only.',
      answer_mode: 'external',
      retrieval_notice: 'PubMed retrieval was unavailable.',
    });

    render(<AIAssistant />);
    fireEvent.change(screen.getByLabelText('Research question'), { target: { value: 'What is the current health estimate?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ask AccessBridge' }));

    expect(await screen.findByText('External evidence')).toBeTruthy();
    expect(screen.getByText('External source')).toBeTruthy();
    expect(screen.getByText('Publisher: Centers for Disease Control and Prevention')).toBeTruthy();
    expect(screen.getByText('Dataset vintage: 2025 release')).toBeTruthy();
    expect(screen.getByRole('status').textContent).toContain('PubMed retrieval was unavailable.');
    expect(screen.getByRole('link', { name: 'CDC PLACES 2025' }).getAttribute('href')).toBe('https://data.cdc.gov/example');
  });
});

import { afterEach, describe, expect, it, vi } from 'vitest';
import { askResearchAssistant, type AssistantAnswer } from './assistantApi';

function mockResponse(body: string, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: vi.fn().mockResolvedValue(body),
  } as unknown as Response;
}

const validAnswer: AssistantAnswer = {
  explanation: 'Documented local response.',
  supporting_data: [],
  documented_evidence: [],
  computed_results: [],
  ai_interpretation: 'Not applicable.',
  source_references: [],
  zcta_ids: [],
  facility_ids: [],
  disclaimer: 'Exploratory research only.',
};

describe('assistant API response parsing', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('reports an empty response with the HTTP status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(mockResponse('  ', 204)));

    await expect(askResearchAssistant('Question', [])).rejects.toThrow('empty response (HTTP 204)');
  });

  it('reports invalid JSON without exposing the response body', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(mockResponse('<html>secret-key</html>', 502)));

    const request = askResearchAssistant('Question', []);
    await expect(request).rejects.toThrow(
      'invalid or incomplete response (HTTP 502)',
    );
    await expect(request).rejects.not.toThrow('secret-key');
  });

  it('preserves a valid JSON error response for HTTP errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(mockResponse(
      JSON.stringify({ detail: 'API credits need attention.' }), 429,
    )));

    await expect(askResearchAssistant('Question', [])).rejects.toThrow('API credits need attention.');
  });

  it('parses a successful valid assistant response', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(mockResponse(JSON.stringify(validAnswer))));

    await expect(askResearchAssistant('Question', [])).resolves.toEqual(validAnswer);
  });

  it('rejects malformed evidence fields before the UI renders them', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(mockResponse(JSON.stringify({
      ...validAnswer,
      documented_evidence: [{ source: 42, excerpt: 'Invalid source shape.' }],
    }))));

    await expect(askResearchAssistant('Question', [])).rejects.toThrow('incomplete response');
  });

  it('turns an interrupted response body into a timeout message', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: vi.fn().mockRejectedValue(new DOMException('Request aborted', 'AbortError')),
    }));

    await expect(askResearchAssistant('Question', [])).rejects.toThrow(
      'The assistant request timed out. Please try again.',
    );
  });

  it('distinguishes a network failure before an HTTP response arrives', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));

    await expect(askResearchAssistant('Question', [])).rejects.toThrow(
      'Could not reach the assistant service.',
    );
  });
});


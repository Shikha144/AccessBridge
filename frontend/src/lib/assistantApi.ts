export interface AssistantSourceReference {
  label: string;
  path?: string;
  url?: string;
}

export interface AssistantEvidence {
  tool: string;
  arguments: Record<string, unknown>;
  data: unknown;
  source_references: AssistantSourceReference[];
}

export interface AssistantAnswer {
  explanation: string;
  supporting_data: AssistantEvidence[];
  documented_evidence: Array<{ source: string; excerpt: string }>;
  computed_results: AssistantEvidence[];
  ai_interpretation: string;
  source_references: AssistantSourceReference[];
  zcta_ids: string[];
  facility_ids: string[];
  disclaimer: string;
}

const API_BASE = (import.meta.env.VITE_API_BASE ?? '').replace(/\/+$/, '');
const REQUEST_TIMEOUT_MS = 60_000;

export async function askResearchAssistant(query: string, zctaIds: string[]): Promise<AssistantAnswer> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const response = await fetch(`${API_BASE}/api/assistant/query`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ query, zcta_ids: zctaIds }),
      signal: controller.signal,
    });
    const responseText = await response.text();
    if (!responseText.trim()) {
      throw new Error(`The assistant returned an empty response (HTTP ${response.status}).`);
    }
    let rawPayload: unknown;
    try {
      rawPayload = JSON.parse(responseText);
    } catch {
      throw new Error(`The assistant service returned an invalid or incomplete response (HTTP ${response.status}).`);
    }
    if (!rawPayload || typeof rawPayload !== 'object' || Array.isArray(rawPayload)) {
      throw new Error('The assistant returned an invalid response. Please try again.');
    }
    const payload = rawPayload as Partial<AssistantAnswer> & { detail?: string };
    if (!response.ok) {
      throw new Error(
        (typeof payload.detail === 'string' && payload.detail)
        || `Assistant request failed with HTTP ${response.status}.`,
      );
    }
    if (
      typeof payload.explanation !== 'string'
      || !Array.isArray(payload.supporting_data)
      || !Array.isArray(payload.documented_evidence)
      || !Array.isArray(payload.computed_results)
      || typeof payload.ai_interpretation !== 'string'
      || !Array.isArray(payload.source_references)
      || !Array.isArray(payload.zcta_ids)
      || !Array.isArray(payload.facility_ids)
      || typeof payload.disclaimer !== 'string'
    ) {
      throw new Error('The assistant returned an incomplete response. Please try again.');
    }
    return payload as AssistantAnswer;
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new Error('The assistant request timed out. Please try again.');
    }
    if (error instanceof TypeError) {
      throw new Error('Could not reach the assistant service. Check the API connection and try again.');
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

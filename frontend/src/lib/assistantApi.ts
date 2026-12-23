export interface AssistantSourceReference {
  label: string;
  path?: string;
  url?: string;
  origin?: 'local' | 'external';
  publisher?: string;
  published_date?: string | null;
  retrieved_at?: string | null;
  dataset_vintage?: string | null;
}

export interface AssistantDocumentedEvidence {
  source: string;
  excerpt: string;
  origin?: 'local' | 'external';
  publisher?: string | null;
  url?: string | null;
  published_date?: string | null;
  retrieved_at?: string | null;
  dataset_vintage?: string | null;
  limitations?: string | null;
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
  documented_evidence: AssistantDocumentedEvidence[];
  computed_results: AssistantEvidence[];
  ai_interpretation: string;
  source_references: AssistantSourceReference[];
  zcta_ids: string[];
  facility_ids: string[];
  disclaimer: string;
  answer_mode?: 'local' | 'external' | 'combined' | 'ai_synthesized' | 'insufficient';
  retrieval_notice?: string | null;
}

const API_BASE = (import.meta.env.VITE_API_BASE ?? '').replace(/\/+$/, '');
const REQUEST_TIMEOUT_MS = 60_000;

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string');
}

function isSourceReference(value: unknown): value is AssistantSourceReference {
  if (!isRecord(value) || typeof value.label !== 'string') return false;
  return ['path', 'url', 'origin', 'publisher', 'published_date', 'retrieved_at', 'dataset_vintage']
    .every((key) => value[key] === undefined || value[key] === null || typeof value[key] === 'string');
}

function isDocumentedEvidence(value: unknown): value is AssistantDocumentedEvidence {
  if (!isRecord(value) || typeof value.source !== 'string' || typeof value.excerpt !== 'string') return false;
  return ['origin', 'publisher', 'url', 'published_date', 'retrieved_at', 'dataset_vintage', 'limitations']
    .every((key) => value[key] === undefined || value[key] === null || typeof value[key] === 'string');
}

function isAssistantEvidence(value: unknown): value is AssistantEvidence {
  return isRecord(value)
    && typeof value.tool === 'string'
    && isRecord(value.arguments)
    && Array.isArray(value.source_references)
    && value.source_references.every(isSourceReference)
    && 'data' in value;
}

function isAssistantAnswer(value: unknown): value is AssistantAnswer {
  if (!isRecord(value)
    || typeof value.explanation !== 'string'
    || typeof value.ai_interpretation !== 'string'
    || typeof value.disclaimer !== 'string'
    || !Array.isArray(value.supporting_data)
    || !value.supporting_data.every(isAssistantEvidence)
    || !Array.isArray(value.documented_evidence)
    || !value.documented_evidence.every(isDocumentedEvidence)
    || !Array.isArray(value.computed_results)
    || !value.computed_results.every(isAssistantEvidence)
    || !Array.isArray(value.source_references)
    || !value.source_references.every(isSourceReference)
    || !isStringArray(value.zcta_ids)
    || !isStringArray(value.facility_ids)) return false;
  return (value.answer_mode === undefined
    || ['local', 'external', 'combined', 'ai_synthesized', 'insufficient'].includes(String(value.answer_mode)))
    && (value.retrieval_notice === undefined || value.retrieval_notice === null || typeof value.retrieval_notice === 'string');
}

export async function askResearchAssistant(query: string, zctaIds: string[]): Promise<AssistantAnswer> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  let responseReceived = false;
  try {
    const response = await fetch(`${API_BASE}/api/assistant/query`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ query, zcta_ids: zctaIds }),
      signal: controller.signal,
    });
    responseReceived = true;
    const responseText = await response.text();
    if (!responseText.trim()) {
      throw new Error(`The assistant service returned an empty response (HTTP ${response.status}). Please try again.`);
    }
    let rawPayload: unknown;
    try {
      rawPayload = JSON.parse(responseText);
    } catch {
      throw new Error(`The assistant service returned an invalid or incomplete response (HTTP ${response.status}). Please try again.`);
    }
    if (!isRecord(rawPayload)) {
      throw new Error('The assistant returned an invalid response. Please try again.');
    }
    const payload = rawPayload as Partial<AssistantAnswer> & { detail?: string };
    if (!response.ok) {
      throw new Error(
        (typeof payload.detail === 'string' && payload.detail)
        || `Assistant request failed with HTTP ${response.status}.`,
      );
    }
    if (!isAssistantAnswer(payload)) {
      throw new Error('The assistant returned an incomplete response. Please try again.');
    }
    return payload;
  } catch (error) {
    if ((error instanceof DOMException && error.name === 'AbortError') || controller.signal.aborted) {
      throw new Error('The assistant request timed out. Please try again.');
    }
    if (error instanceof TypeError) {
      if (responseReceived) {
        throw new Error('The assistant response was interrupted before it finished. Please retry the request.');
      }
      throw new Error('Could not reach the assistant service. Check the network connection and try again.');
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

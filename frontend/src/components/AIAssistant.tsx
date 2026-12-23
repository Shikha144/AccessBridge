import { useEffect, useRef, useState, type FormEvent } from 'react';
import {
  askResearchAssistant,
  type AssistantAnswer,
} from '../lib/assistantApi';

const STARTERS = [
  'Compare poverty, food insecurity, and health access in ZCTAs 43547 and 43620.',
  'Which study areas have the greatest food insecurity?',
  'Show nearby HRSA-listed facilities for ZCTA 43547.',
  'Explain the difference between the straight-line and network measures.',
];

export default function AIAssistant({ initialZctaIds = [], onSelectZcta }: { initialZctaIds?: string[]; onSelectZcta?: (zcta: string) => boolean }) {
  const [query, setQuery] = useState('');
  const [zctaText, setZctaText] = useState([...new Set(initialZctaIds)].slice(0, 5).join(', '));
  const [answer, setAnswer] = useState<AssistantAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const inFlight = useRef(false);
  const requestId = useRef(0);

  useEffect(() => () => {
    requestId.current += 1;
    inFlight.current = false;
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (inFlight.current) return;
    const cleanQuery = query.trim();
    const zctaIds = [...new Set(zctaText.split(',').map((item) => item.trim()).filter(Boolean))];
    if (cleanQuery.length < 3) {
      setError('Enter a research question with at least 3 characters.');
      setAnswer(null);
      return;
    }
    if (zctaIds.length > 5 || zctaIds.some((zcta) => !/^\d{5}$/.test(zcta))) {
      setError('Enter up to five comma-separated five-digit ZCTAs.');
      setAnswer(null);
      return;
    }
    setLoading(true);
    setError(null);
    setAnswer(null);
    inFlight.current = true;
    const currentRequest = ++requestId.current;
    try {
      const result = await askResearchAssistant(cleanQuery, zctaIds);
      if (requestId.current === currentRequest) setAnswer(result);
    } catch (reason) {
      if (requestId.current === currentRequest) {
        setError(reason instanceof Error ? reason.message : 'The assistant request failed. Please try again.');
      }
    } finally {
      if (requestId.current === currentRequest) {
        inFlight.current = false;
        setLoading(false);
      }
    }
  };

  return (
    <main className="assistant-page">
      <section className="assistant-card">
        <p className="assistant-eyebrow">AccessBridge · Lucas County, Ohio</p>
        <h2>AI Research Assistant</h2>
        <p className="assistant-intro">
          Ask about the published health, socioeconomic, HRSA proximity, and road-network
          accessibility results. The assistant retrieves evidence from AccessBridge data tools
          before explaining it.
        </p>

        <form onSubmit={(event) => void submit(event)} className="assistant-form">
          <label htmlFor="assistant-question">Research question</label>
          <textarea
            id="assistant-question"
            rows={4}
            maxLength={2000}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Ask a question about the 26 Lucas County study ZCTAs..."
            required
          />
          <label htmlFor="assistant-zctas">ZCTA context (optional, up to 5)</label>
          <input
            id="assistant-zctas"
            value={zctaText}
            onChange={(event) => setZctaText(event.target.value)}
            placeholder="e.g. 43547, 43620"
            inputMode="numeric"
          />
          <button type="submit" disabled={loading}>
            {loading ? 'Researching…' : 'Ask AccessBridge'}
          </button>
        </form>

        <div className="assistant-starters" aria-label="Example questions">
          {STARTERS.map((starter) => (
            <button type="button" key={starter} onClick={() => setQuery(starter)} disabled={loading}>
              {starter}
            </button>
          ))}
        </div>

        {loading && (
          <p role="status" className="assistant-status">
            Retrieving AccessBridge data and preparing an evidence-based response…
          </p>
        )}
        {error && <p role="alert" className="assistant-error">{error}</p>}

        {answer && (
          <section aria-label="Assistant response" className="assistant-answer">
            <h3>Research answer</h3>
            <p className="assistant-evidence-origin">
              {answer.answer_mode === 'combined' ? 'Combined local and external evidence' :
                answer.answer_mode === 'external' ? 'External evidence' :
                  answer.answer_mode === 'ai_synthesized' ? 'AI synthesis from retrieved evidence' :
                    answer.answer_mode === 'insufficient' ? 'Evidence insufficient' : 'Local AccessBridge evidence'}
            </p>
            <p className="assistant-explanation">{answer.explanation}</p>
            {answer.retrieval_notice && <p role="status" className="assistant-retrieval-notice">{answer.retrieval_notice}</p>}
            {(answer.zcta_ids.length > 0 || answer.facility_ids.length > 0) && (
              <p className="assistant-identifiers">
                {answer.zcta_ids.length > 0 && <><strong>ZCTAs:</strong> {answer.zcta_ids.map((id) => <button type="button" key={id} onClick={() => { if (onSelectZcta && !onSelectZcta(id)) setError(`ZCTA ${id} is not available in the current map.`); }}>{id}</button>)}</>}
                {answer.zcta_ids.length > 0 && answer.facility_ids.length > 0 && ' · '}
                {answer.facility_ids.length > 0 && <><strong>Facility IDs:</strong> {answer.facility_ids.join(', ')}</>}
              </p>
            )}

            <h4>Research evidence</h4>
            {answer.documented_evidence.length ? <ul className="assistant-sources">{answer.documented_evidence.map((item, index) => <li key={`${item.source}-${index}`}>
              <small>{item.origin === 'external' ? 'External source' : 'AccessBridge documentation'}</small>
              <p>{item.url ? <a href={item.url} target="_blank" rel="noreferrer">{item.source}</a> : item.source}</p>
              {item.publisher && <small>Publisher: {item.publisher}</small>}
              {item.dataset_vintage && <small>Dataset vintage: {item.dataset_vintage}</small>}
              {item.published_date && <small>Published: {item.published_date}</small>}
              {item.retrieved_at && <small>Retrieved: {item.retrieved_at}</small>}
              <p>{item.excerpt}</p>
              {item.limitations && <small>Limitation: {item.limitations}</small>}
            </li>)}</ul> : <p>No relevant evidence passage was retrieved.</p>}
            <h4>Computed results</h4>
            <div className="assistant-evidence">
              {answer.computed_results.map((evidence, index) => (
                <details key={`${evidence.tool}-${index}`}>
                  <summary>{evidence.tool.replace(/_/g, ' ')}</summary>
                  <pre>{JSON.stringify(evidence.data, null, 2)}</pre>
                </details>
              ))}
            </div>

            <h4>Sources</h4>
            <ul className="assistant-sources">
              {answer.source_references.map((source) => (
                <li key={`${source.path ?? ''}-${source.url ?? ''}`}>
                  {source.url
                    ? <a href={source.url} target="_blank" rel="noreferrer">{source.label}</a>
                    : <span>{source.label}</span>}
                  {source.path && <small>{source.path}</small>}
                </li>
              ))}
            </ul>
            <p className="assistant-disclaimer">{answer.disclaimer}</p>
          </section>
        )}
      </section>
    </main>
  );
}

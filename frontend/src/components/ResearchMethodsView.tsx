import { useEffect, useState, type ReactNode } from 'react';

type JsonRecord = Record<string, unknown>;
type LocalStatistic = {
  local_moran_i: number;
  local_moran_z_score: number | null;
  permutation_p: number;
  cluster: string;
  gi_star_z_score: number | null;
  gi_star_permutation_p: number;
  gi_star_cluster: string;
};
type SpatialIndicator = {
  status: string;
  description?: string;
  global_moran_i?: number;
  global_moran_permutation_p?: number;
  available_count?: number;
  missing_zctas?: string[];
  local_results?: LocalStatistic[];
};
interface SpatialResults {
  run_id: string;
  n_zctas: number;
  permutations: number;
  spatial_weights: { definition: string; connected_component_count: number; repaired_islands: string[] };
  indicator_associations: Record<string, SpatialIndicator>;
  equity: {
    gini_coefficient_facility_opportunities_5km: number | null;
    lorenz_curve_facility_opportunities_5km: {
      population_share: number[];
      cumulative_access_opportunity_share: number[];
      interpretation: string;
    };
    access_by_poverty_quartile: {
      group_definition: string;
      interpretation: string;
      population_weighted_facility_opportunities_within_5km: {
        lowest_poverty_quartile: number;
        highest_poverty_quartile: number;
        high_minus_low: number;
      };
    };
  };
  area_level_health_equity_relationships: Record<string, {
    status: string;
    spearman_rho: number | null;
    two_sided_p_value: number | null;
    n: number;
    interpretation?: string;
  }>;
  spatial_regression: {
    status: string;
    outcome: string;
    sample_size: number;
    interpretation: string;
    ols_residual_moran_i: number | null;
    ols: SpatialModel;
    spatial_lag: SpatialModel;
    spatial_error: SpatialModel;
  };
  zcta_results: Record<string, Record<string, LocalStatistic | number>>;
  limitations: string[];
}
interface SpatialModel {
  r_squared_or_pseudo_r_squared: number;
  terms: Array<{
    term: string;
    estimate: number;
    standard_error: number | null;
    p_value: number | null;
  }>;
}
interface SufficiencyResults {
  run_id: string;
  status: string;
  study_observations: number;
  observation_unit: string;
  reason: string;
  methods_implemented?: string[];
  reusable_methods?: string[];
  additional_inputs_required?: string[];
  mitigation_warning?: string;
  protected_or_valid_subgroup_attributes_available?: boolean;
  longitudinal_outcome_series_available?: boolean;
}
interface ResearchMethodsData {
  spatial: SpatialResults;
  fairml: SufficiencyResults;
  healthpredict: SufficiencyResults;
}

const FILES = {
  spatial: '/research-methods-v2/spatial.json',
  fairml: '/research-methods-v2/fairml.json',
  healthpredict: '/research-methods-v2/healthpredict.json',
} as const;
const REPORTS = {
  spatial: '/research-methods-v2/spatial_report.md',
  fairml: '/research-methods-v2/fairml_report.md',
  healthpredict: '/research-methods-v2/healthpredict_report.md',
} as const;
const INDICATOR_LABELS: Record<string, string> = {
  diabetes_pct: 'CDC PLACES · diabetes',
  high_blood_pressure_pct: 'CDC PLACES · high blood pressure',
  depression_pct: 'CDC PLACES · depression',
  foodinsecu_pct: 'CDC PLACES · food insecurity',
  poverty_rate_pct: 'ACS · poverty',
  median_household_income_usd: 'ACS · median household income',
  no_vehicle_household_rate_pct: 'ACS · no-vehicle households',
  network_facility_opportunities_5km: 'Engine v3 · facility records within 5 km',
  network_hansen_count_potential_5km: 'Engine v3 · Hansen-style count potential',
};

function isRecord(value: unknown): value is JsonRecord {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function requireRecord(value: unknown, label: string): JsonRecord {
  if (!isRecord(value)) throw new Error(`${label} must be a JSON object`);
  return value;
}

function finiteNumber(value: unknown, label: string): value is number {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new Error(`${label} must be a finite number`);
  }
  return true;
}

function nullableFiniteNumber(value: unknown, label: string): void {
  if (value !== null) finiteNumber(value, label);
}

function loadSpatial(value: unknown): SpatialResults {
  const raw = requireRecord(value, 'Spatial results');
  if (raw.schema_version !== 1 || typeof raw.run_id !== 'string'
      || !/^lucas-spatial-statistics-v1\.0\.0-[a-f0-9]{20}$/.test(raw.run_id)
      || raw.n_zctas !== 26) {
    throw new Error('Spatial result schema or Lucas County run identity is invalid');
  }
  const associations = requireRecord(raw.indicator_associations, 'Spatial indicator associations');
  const zctas = requireRecord(raw.zcta_results, 'Spatial ZCTA results');
  if (Object.keys(zctas).length !== 26) throw new Error('Expected exactly 26 spatial ZCTA results');
  for (const [id, rowValue] of Object.entries(zctas)) {
    if (!/^\d{5}$/.test(id)) throw new Error(`Invalid spatial ZCTA ID ${id}`);
    const row = requireRecord(rowValue, `ZCTA ${id} statistics`);
    for (const [name, result] of Object.entries(row)) {
      if (typeof result === 'number') finiteNumber(result, `${id} ${name}`);
      else if (isRecord(result)) {
        for (const field of ['local_moran_i', 'permutation_p', 'gi_star_permutation_p']) {
          nullableFiniteNumber(result[field], `${id} ${name} ${field}`);
        }
        nullableFiniteNumber(result.local_moran_z_score, `${id} ${name} local_moran_z_score`);
        nullableFiniteNumber(result.gi_star_z_score, `${id} ${name} gi_star_z_score`);
        if (typeof result.cluster !== 'string' || typeof result.gi_star_cluster !== 'string') {
          throw new Error(`Invalid cluster labels for ${id} ${name}`);
        }
      } else {
        throw new Error(`Invalid spatial result value for ${id} ${name}`);
      }
    }
  }
  for (const [name, indicatorValue] of Object.entries(associations)) {
    const indicator = requireRecord(indicatorValue, `${name} spatial statistics`);
    if (indicator.status === 'estimated_exploratory') {
      if (typeof indicator.global_moran_i !== 'number'
          || !Number.isFinite(indicator.global_moran_i)
          || typeof indicator.global_moran_permutation_p !== 'number'
          || !Number.isFinite(indicator.global_moran_permutation_p)
          || !Array.isArray(indicator.local_results)
          || indicator.local_results.length !== Number(indicator.available_count)) {
        throw new Error(`Invalid spatial statistics for ${name}`);
      }
      for (const result of indicator.local_results) {
        const local = requireRecord(result, `${name} local statistic`);
        finiteNumber(local.local_moran_i, `${name} local Moran's I`);
        nullableFiniteNumber(local.local_moran_z_score, `${name} local Moran z-score`);
        finiteNumber(local.permutation_p, `${name} local Moran p-value`);
        finiteNumber(local.gi_star_permutation_p, `${name} Gi* p-value`);
        nullableFiniteNumber(local.gi_star_z_score, `${name} Gi* z-score`);
      }
    }
  }
  const equity = requireRecord(raw.equity, 'Spatial equity results');
  const lorenz = requireRecord(equity.lorenz_curve_facility_opportunities_5km, 'Lorenz curve');
  if (!Array.isArray(lorenz.population_share)
      || !Array.isArray(lorenz.cumulative_access_opportunity_share)
      || lorenz.population_share.length !== lorenz.cumulative_access_opportunity_share.length) {
    throw new Error('Spatial Lorenz curve coordinates are invalid');
  }
  const populationShares = lorenz.population_share;
  const opportunityShares = lorenz.cumulative_access_opportunity_share;
  populationShares.forEach((value, index) => {
    finiteNumber(value, `Lorenz population share ${index}`);
    finiteNumber(opportunityShares[index], `Lorenz opportunity share ${index}`);
  });
  nullableFiniteNumber(equity.gini_coefficient_facility_opportunities_5km, 'Accessibility Gini');
  const quartileResults = requireRecord(equity.access_by_poverty_quartile, 'Poverty-quartile comparison');
  const quartileValues = requireRecord(
    quartileResults.population_weighted_facility_opportunities_within_5km,
    'Poverty-quartile accessibility estimates',
  );
  for (const [name, number] of Object.entries(quartileValues)) finiteNumber(number, name);
  const regression = requireRecord(raw.spatial_regression, 'Spatial regression');
  for (const name of ['ols', 'spatial_lag', 'spatial_error']) {
    const model = requireRecord(regression[name], `${name} regression`);
    finiteNumber(model.r_squared_or_pseudo_r_squared, `${name} R-squared`);
    if (!Array.isArray(model.terms)) throw new Error(`${name} regression terms must be an array`);
    for (const item of model.terms) {
      const term = requireRecord(item, `${name} coefficient`);
      finiteNumber(term.estimate, `${name} coefficient estimate`);
      nullableFiniteNumber(term.standard_error, `${name} coefficient standard error`);
      nullableFiniteNumber(term.p_value, `${name} coefficient p-value`);
    }
  }
  const relationships = requireRecord(raw.area_level_health_equity_relationships, 'Area-level health-equity associations');
  for (const [name, value] of Object.entries(relationships)) {
    const association = requireRecord(value, `${name} association`);
    nullableFiniteNumber(association.spearman_rho, `${name} Spearman rho`);
    nullableFiniteNumber(association.two_sided_p_value, `${name} p-value`);
    finiteNumber(association.n, `${name} sample size`);
  }
  return raw as unknown as SpatialResults;
}

function loadSufficiency(value: unknown, module: string, prefix: string): SufficiencyResults {
  const raw = requireRecord(value, `${module} assessment`);
  if (raw.schema_version !== 1 || typeof raw.run_id !== 'string'
      || !raw.run_id.startsWith(prefix)
      || typeof raw.status !== 'string'
      || typeof raw.reason !== 'string'
      || raw.study_observations !== 26) {
    throw new Error(`${module} assessment schema or study identity is invalid`);
  }
  for (const field of ['methods_implemented', 'reusable_methods', 'additional_inputs_required']) {
    const items = raw[field];
    if (items !== undefined && (!Array.isArray(items) || items.some((item) => typeof item !== 'string'))) {
      throw new Error(`${module} ${field} must be an array of strings`);
    }
  }
  return raw as unknown as SufficiencyResults;
}

async function loadResearchMethods(): Promise<ResearchMethodsData> {
  const responses = await Promise.all(Object.values(FILES).map((path) => fetch(path)));
  const failed = responses.find((response) => !response.ok);
  if (failed) throw new Error(`Research methods data request failed: HTTP ${failed.status}`);
  const [spatial, fairml, healthpredict] = await Promise.all(responses.map((response) => response.json()));
  return {
    spatial: loadSpatial(spatial),
    fairml: loadSufficiency(fairml, 'FairML', 'lucas-fairml-assessment-v1.0.0-'),
    healthpredict: loadSufficiency(healthpredict, 'HealthPredict', 'lucas-healthpredict-readiness-v1.0.0-'),
  };
}

export default function ResearchMethodsView({ onBack }: { onBack: () => void }) {
  const [data, setData] = useState<ResearchMethodsData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [module, setModule] = useState<'spatial' | 'fairml' | 'healthpredict'>('spatial');
  const [indicator, setIndicator] = useState('diabetes_pct');

  useEffect(() => {
    let active = true;
    loadResearchMethods()
      .then((loaded) => { if (active) setData(loaded); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : String(reason)); });
    return () => { active = false; };
  }, []);

  return (
    <main className="absolute inset-x-0 bottom-0 top-[112px] overflow-y-auto bg-[#F7F8FA] px-3 py-3 sm:top-[68px] sm:px-5 sm:py-5">
      <div className="mx-auto mb-4 max-w-7xl">
        <button type="button" onClick={onBack} className="min-h-9 rounded border border-[#B8C5CB] bg-white px-3 text-sm font-medium text-[#14545A]">
          ← Back to Research insights
        </button>
      </div>
      <div className="mx-auto max-w-7xl space-y-4">
        <header className="rounded-lg border border-[#D8E1E5] bg-white p-5 shadow-sm">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#17636A]">Ohio healthcare research methods</p>
          <h2 className="mt-1 font-serif text-2xl text-[#14181F]">Spatial equity, FairML &amp; HealthPredict</h2>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-[#454E5A]">
            Spatial findings use the validated ACS, CDC PLACES and Engine v3 inputs. Predictive and fairness results are not reported where the 26-ZCTA cross-section lacks valid labels or subgroup data.
          </p>
        </header>
        {error ? (
          <div role="alert" className="rounded-lg border border-red-300 bg-white p-5 text-sm text-red-900">
            Research-method outputs could not be loaded: {error}
          </div>
        ) : !data ? (
          <p role="status" className="rounded-lg border border-[#D8E1E5] bg-white p-5 text-sm text-[#37424D]">Loading validated research-method outputs…</p>
        ) : (
          <>
            <div role="tablist" aria-label="Research methods" className="flex flex-wrap gap-2">
              <ModuleTab selected={module === 'spatial'} onClick={() => setModule('spatial')}>Spatial statistics &amp; equity</ModuleTab>
              <ModuleTab selected={module === 'fairml'} onClick={() => setModule('fairml')}>FairML explainability</ModuleTab>
              <ModuleTab selected={module === 'healthpredict'} onClick={() => setModule('healthpredict')}>HealthPredict</ModuleTab>
            </div>
            {module === 'spatial'
              ? <SpatialPanel data={data.spatial} indicator={indicator} onIndicator={setIndicator} />
              : module === 'fairml'
                ? <ReadinessPanel title="FairML explainability" data={data.fairml} report={REPORTS.fairml} />
                : <ReadinessPanel title="HealthPredict" data={data.healthpredict} report={REPORTS.healthpredict} />}
          </>
        )}
      </div>
    </main>
  );
}

function ModuleTab({ selected, onClick, children }: { selected: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button role="tab" aria-selected={selected} onClick={onClick} className={`min-h-10 rounded-md px-4 text-sm font-semibold ${selected ? 'bg-[#14545A] text-white' : 'border border-[#B8C5CB] bg-white text-[#14545A]'}`}>
      {children}
    </button>
  );
}

function SpatialPanel({ data, indicator, onIndicator }: { data: SpatialResults; indicator: string; onIndicator: (value: string) => void }) {
  const selectedIndicator = data.indicator_associations[indicator];
  const zctaRows = Object.entries(data.zcta_results).sort(([left], [right]) => left.localeCompare(right));
  const poverty = data.equity.access_by_poverty_quartile.population_weighted_facility_opportunities_within_5km;
  const curve = data.equity.lorenz_curve_facility_opportunities_5km;
  const plotPath = curve.population_share.map((share, index) => {
    const x = 30 + share * 320;
    const y = 200 - curve.cumulative_access_opportunity_share[index] * 170;
    return `${index === 0 ? 'M' : 'L'} ${x} ${y}`;
  }).join(' ');
  const regression = data.spatial_regression;

  return (
    <div className="space-y-4">
      <section className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.14em] text-[#17636A]">Precomputed spatial statistics · Lucas County, 2020 ZCTAs</p>
            <h3 className="mt-1 font-serif text-xl text-[#202833]">Global &amp; local spatial patterns</h3>
            <p className="mt-1 break-all font-mono text-xs text-[#596470]">Run ID: {data.run_id}</p>
          </div>
          <a className="text-sm font-medium text-[#14545A] underline" href={REPORTS.spatial}>Spatial methods report</a>
        </div>
        <label htmlFor="spatial-indicator" className="mt-4 block text-sm font-semibold text-[#202833]">Indicator for local cluster inspection</label>
        <select id="spatial-indicator" value={indicator} onChange={(event) => onIndicator(event.target.value)} className="mt-1 min-h-10 w-full max-w-xl rounded border border-[#B8C5CB] bg-white px-3 text-sm">
          {Object.keys(data.indicator_associations).map((key) => <option key={key} value={key}>{INDICATOR_LABELS[key] ?? key}</option>)}
        </select>
        <p className="mt-2 text-sm text-[#37424D]">
          Global Moran’s I: <strong>{formatNumber(selectedIndicator?.global_moran_i, 3)}</strong> · permutation p: <strong>{formatNumber(selectedIndicator?.global_moran_permutation_p, 3)}</strong> · n = {selectedIndicator?.available_count ?? 0}.
        </p>
        <p className="mt-1 text-xs leading-5 text-[#596470]">
          Queen contiguity with row-standardized weights for Moran statistics; {data.spatial_weights.connected_component_count} connected component(s). Local p-values are unadjusted across locations and indicators.
        </p>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <thead><tr className="border-b border-[#D8E1E5] text-xs text-[#596470]"><th className="py-2 pr-3">ZCTA</th><th className="py-2 pr-3">Local Moran cluster</th><th className="py-2 pr-3">LISA p</th><th className="py-2 pr-3">Gi* cluster</th><th className="py-2">Gi* z</th></tr></thead>
            <tbody>{zctaRows.map(([id, values]) => {
              const statistic = values[indicator] as LocalStatistic | undefined;
              return <tr key={id} className="border-b border-[#E6EAED]"><th className="py-2 pr-3 font-medium">{id}</th><td className="py-2 pr-3">{statistic?.cluster ?? 'Not available'}</td><td className="py-2 pr-3">{formatNumber(statistic?.permutation_p, 3)}</td><td className="py-2 pr-3">{statistic?.gi_star_cluster ?? 'Not available'}</td><td className="py-2">{formatNumber(statistic?.gi_star_z_score, 2)}</td></tr>;
            })}</tbody>
          </table>
        </div>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <article className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm">
          <h3 className="font-serif text-lg text-[#202833]">Population-weighted Lorenz curve</h3>
          <p className="mt-1 text-sm text-[#454E5A]">Facility-record opportunities within 5 km, weighted by complete-ZCTA ACS population.</p>
          <svg viewBox="0 0 380 230" role="img" aria-label="Lorenz curve for population-weighted facility opportunities within five kilometers" className="mt-2 w-full max-w-lg">
            <line x1="30" y1="200" x2="350" y2="30" stroke="#AAB6BC" strokeDasharray="5 5" />
            <path d={plotPath} fill="none" stroke="#14545A" strokeWidth="3" />
            <line x1="30" y1="200" x2="350" y2="200" stroke="#596470" />
            <line x1="30" y1="200" x2="30" y2="30" stroke="#596470" />
            <text x="190" y="225" textAnchor="middle" fontSize="11">Cumulative share of population</text>
            <text x="12" y="110" textAnchor="middle" fontSize="11" transform="rotate(-90 12 110)">Cumulative opportunity share</text>
          </svg>
          <p className="text-sm"><strong>Population-weighted Gini:</strong> {formatNumber(data.equity.gini_coefficient_facility_opportunities_5km, 3)}</p>
          <p className="mt-1 text-xs leading-5 text-[#596470]">{curve.interpretation}</p>
        </article>
        <article className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm">
          <h3 className="font-serif text-lg text-[#202833]">Socioeconomic equity comparison</h3>
          <p className="mt-1 text-sm text-[#454E5A]">{data.equity.access_by_poverty_quartile.group_definition}</p>
          <dl className="mt-3 grid grid-cols-2 gap-3 text-sm">
            <Metric label="Lowest-poverty quartile: weighted site records" value={poverty.lowest_poverty_quartile.toFixed(2)} />
            <Metric label="Highest-poverty quartile: weighted site records" value={poverty.highest_poverty_quartile.toFixed(2)} />
            <Metric label="High minus low" value={poverty.high_minus_low.toFixed(2)} />
            <Metric label="Diabetes–poverty Spearman ρ" value={formatNumber(data.area_level_health_equity_relationships.diabetes_and_poverty?.spearman_rho, 3)} />
          </dl>
          <p className="mt-3 text-xs leading-5 text-[#596470]">{data.equity.access_by_poverty_quartile.interpretation} This is not a validated underserved-area result.</p>
        </article>
      </section>

      <section className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm">
        <h3 className="font-serif text-lg text-[#202833]">Exploratory spatial regression · diabetes prevalence</h3>
        <p className="mt-1 text-sm leading-6 text-[#454E5A]">{regression.interpretation} Predictors are poverty rate and Engine v3 facility-record opportunities within 5 km, standardized by one standard deviation. Models are descriptive, not causal or individual risk models.</p>
        <div className="mt-3 grid gap-3 md:grid-cols-3">
          <RegressionCard title="OLS" model={regression.ols} />
          <RegressionCard title="Spatial lag" model={regression.spatial_lag} />
          <RegressionCard title="Spatial error" model={regression.spatial_error} />
        </div>
      </section>
      <p className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm leading-6 text-amber-950">
        Small-area estimates, 26 analytical units, sensitivity to spatial weights, and multiple local tests limit inference. Local cluster p-values are not multiplicity-adjusted. Population weights represent complete ZCTAs, not individual-level observations.
      </p>
    </div>
  );
}

function RegressionCard({ title, model }: { title: string; model: SpatialModel }) {
  return (
    <article className="rounded border border-[#E1E7E9] p-3">
      <h4 className="font-semibold text-[#202833]">{title} · R²/pseudo-R² {model.r_squared_or_pseudo_r_squared.toFixed(3)}</h4>
      <ul className="mt-2 space-y-1 text-xs text-[#37424D]">
        {model.terms.map((term) => (
          <li key={term.term}>{term.term}: {term.estimate.toFixed(3)}{term.p_value == null ? '' : ` · p=${term.p_value.toFixed(3)}`}</li>
        ))}
      </ul>
    </article>
  );
}

function ReadinessPanel({ title, data, report }: { title: string; data: SufficiencyResults; report: string }) {
  const methods = data.methods_implemented ?? data.reusable_methods ?? [];
  return (
    <section className="rounded-lg border border-[#D8E1E5] bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-[#17636A]">Input sufficiency: {data.status.replace(/_/g, ' ')}</p>
          <h3 className="mt-1 font-serif text-xl text-[#202833]">{title}</h3>
          <p className="mt-1 break-all font-mono text-xs text-[#596470]">Run ID: {data.run_id} · n = {data.study_observations}</p>
        </div>
        <a href={report} className="text-sm font-medium text-[#14545A] underline">Assessment report</a>
      </div>
      <p role="note" className="mt-4 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm leading-6 text-amber-950">{data.reason}</p>
      <h4 className="mt-5 font-semibold text-[#202833]">Implemented reusable methods</h4>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-[#37424D]">{methods.map((method) => <li key={method}>{method}</li>)}</ul>
      {data.additional_inputs_required && (
        <>
          <h4 className="mt-5 font-semibold text-[#202833]">Additional validated inputs required</h4>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-[#37424D]">{data.additional_inputs_required.map((item) => <li key={item}>{item}</li>)}</ul>
        </>
      )}
      {data.mitigation_warning && <p className="mt-4 text-xs leading-5 text-[#596470]">{data.mitigation_warning}</p>}
      <p className="mt-4 border-t border-[#E6EAED] pt-3 text-xs text-[#596470]">No fabricated model metrics or predictive scores are presented for the current study.</p>
    </section>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return <div className="rounded bg-[#F7F8FA] p-3"><dt className="text-xs text-[#596470]">{label}</dt><dd className="mt-1 font-mono text-base font-semibold text-[#14545A]">{value}</dd></div>;
}

function formatNumber(value: number | null | undefined, digits: number): string {
  return value == null || !Number.isFinite(value) ? 'Not available' : value.toFixed(digits);
}

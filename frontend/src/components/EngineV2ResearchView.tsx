import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { Layer, Map, NavigationControl, Source, type MapLayerMouseEvent } from 'react-map-gl/maplibre';
import {
  ENGINE_V2_PROVENANCE_PATH,
  ENGINE_V2_REPORT_PATH,
  ENGINE_V2_SCENARIOS,
  loadEngineV2ResearchData,
  type EngineV2DistanceKey,
  type EngineV2ResearchData,
  type EngineV2ScenarioId,
} from '../lib/engineV2Research';
import {
  ENGINE_V3_PROVENANCE_PATH,
  ENGINE_V3_REPORT_PATH,
  loadEngineV3ResearchData,
  type EngineV3ResearchData,
} from '../lib/engineV3Research';

const BASEMAP = 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json';
type MapMeasure = EngineV2DistanceKey | 'engine_v3_nearest_network_path_distance_m';

export default function EngineV2ResearchView({
  onBack,
  backLabel = 'Back to Ohio research',
}: {
  onBack: () => void;
  backLabel?: string;
}) {
  const [data, setData] = useState<EngineV2ResearchData | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [scenarioId, setScenarioId] = useState<EngineV2ScenarioId>('all_classes');
  const [distanceKey, setDistanceKey] = useState<MapMeasure>('network_path_distance_m');
  const [selectedZcta, setSelectedZcta] = useState<string | null>(null);
  const [advancedData, setAdvancedData] = useState<EngineV3ResearchData | null>(null);
  const [advancedError, setAdvancedError] = useState<string | null>(null);
  const [advancedLoading, setAdvancedLoading] = useState(false);

  useEffect(() => {
    let active = true;
    loadEngineV2ResearchData()
      .then((loaded) => {
        if (active) {
          setData(loaded);
          setSelectedZcta('43547');
        }
      })
      .catch((error: unknown) => {
        if (active) setLoadError(error instanceof Error ? error.message : String(error));
      });
    return () => { active = false; };
  }, []);

  const scenario = data?.scenarios[scenarioId] ?? null;
  const advancedScenario = advancedData?.facility_scenarios[scenarioId] ?? null;
  const rows = scenario ? [...scenario.rows.values()].sort((a, b) => a.zcta5.localeCompare(b.zcta5)) : [];
  const selected = selectedZcta && scenario ? scenario.rows.get(selectedZcta) ?? null : null;
  const features = useMemo(() => {
    if (!data || !scenario) return null;
    return {
      type: 'FeatureCollection' as const,
      features: data.features.features.map((feature) => {
        const row = scenario.rows.get(String(feature.properties.zcta5));
        return {
          ...feature,
          properties: {
            ...feature.properties,
            zcta5: row?.zcta5 ?? feature.properties.zcta5,
            map_distance_m: distanceKey === 'engine_v3_nearest_network_path_distance_m'
              ? advancedScenario?.origin_results.get(String(feature.properties.zcta5))?.nearest_network_path_distance_m ?? null
              : row?.[distanceKey] ?? null,
            network_status: row?.network_status ?? null,
            is_selected: row?.zcta5 === selectedZcta,
          },
        };
      }),
    };
  }, [data, scenario, advancedScenario, distanceKey, selectedZcta]);

  if (loadError) {
    return (
      <ResearchFrame onBack={onBack} backLabel={backLabel}>
        <div role="alert" className="mx-auto max-w-3xl rounded-lg border border-red-300 bg-white p-5 text-sm text-red-900 shadow-sm">
          <h2 className="font-semibold">Engine v2 research data could not be loaded</h2>
          <p className="mt-2">{loadError}</p>
        </div>
      </ResearchFrame>
    );
  }
  if (!data) {
    return (
      <ResearchFrame onBack={onBack} backLabel={backLabel}>
        <p role="status" className="mx-auto max-w-3xl rounded-lg border border-[#D8E1E5] bg-white p-5 text-sm text-[#37424D]">
          Loading the precomputed Lucas County Engine v2 research results…
        </p>
      </ResearchFrame>
    );
  }

  if (!data || !scenario || !features) return null;

  const onMapClick = (event: MapLayerMouseEvent) => {
    const id = event.features?.[0]?.properties?.zcta5;
    if (typeof id === 'string' && scenario.rows.has(id)) setSelectedZcta(id);
  };
  const fillExpression = [
    'case',
    ['==', ['get', 'map_distance_m'], null], '#B9C1C7',
    ['step', ['get', 'map_distance_m'],
      '#E8F2F1', 2000, '#B8D7D3', 4000, '#82B7B1', 6000, '#4D8F8A', 10000, '#14545A'],
  ];
  const lineColorExpression = [
    'case',
    ['==', ['get', 'is_selected'], true], '#D55E00',
    '#FFFFFF',
  ];
  const summaryPath = scenario.summary.network_path?.population_weighted?.mean;
  const summaryConnector = scenario.summary.network_including_connectors?.population_weighted?.mean;
  const summaryStraight = scenario.summary.straight_line_same_destination?.population_weighted?.mean;
  const advancedSelected = selectedZcta && advancedScenario
    ? advancedScenario.origin_results.get(selectedZcta) ?? null
    : null;
  const loadAdvancedResults = async () => {
    setAdvancedLoading(true);
    setAdvancedError(null);
    try {
      const loaded = await loadEngineV3ResearchData(data.features.features.map((feature) => String(feature.properties.zcta5)));
      setAdvancedData(loaded);
      setDistanceKey('engine_v3_nearest_network_path_distance_m');
    } catch (error) {
      setAdvancedError(error instanceof Error ? error.message : String(error));
    } finally {
      setAdvancedLoading(false);
    }
  };

  return (
    <ResearchFrame onBack={onBack} backLabel={backLabel}>
      <div className="mx-auto max-w-7xl space-y-4">
        <header className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm sm:p-5">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#17636A]">Precomputed research run · Lucas County, Ohio</p>
          <div className="mt-1 flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-serif text-2xl text-[#14181F]">Healthcare network distance · Engine v2.0.0</h2>
              <p className="mt-1 break-all font-mono text-xs text-[#596470]">Run ID: {data.run_id}</p>
            </div>
            <div className="flex flex-wrap gap-3 text-sm">
              <a className="font-medium text-[#14545A] underline" href={ENGINE_V2_REPORT_PATH}>Run report</a>
              <a className="font-medium text-[#14545A] underline" href={ENGINE_V2_PROVENANCE_PATH}>Provenance manifest</a>
            </div>
          </div>
          <p className="mt-2 text-sm leading-6 text-[#454E5A]">
            Generated {formatUtc(data.generated_utc)} · HRSA: {data.inputs.hrsa_vintage} · {data.inputs.acs_dataset} · archived road graph {data.inputs.network_graph_version}, retrieved {formatUtc(data.inputs.network_graph_retrieved_utc)}.
          </p>
        </header>

        <section aria-label="Engine v2 scenario controls" className="grid gap-3 rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm sm:grid-cols-2">
          <div>
            <label htmlFor="engine-v2-scenario" className="block text-sm font-semibold text-[#202833]">Facility inclusion scenario</label>
            <select id="engine-v2-scenario" value={scenarioId}
              onChange={(event) => setScenarioId(event.target.value as EngineV2ScenarioId)}
              className="mt-1 min-h-10 w-full rounded border border-[#B8C5CB] bg-white px-3 text-sm">
              {ENGINE_V2_SCENARIOS.map((option) => (
                <option key={option.id} value={option.id}>{option.label}</option>
              ))}
            </select>
            <p className="mt-1 text-xs text-[#596470]">
              {scenario.eligible_facility_count} facilities: {scenario.eligible_facility_counts_by_type.Permanent ?? 0} Permanent, {scenario.eligible_facility_counts_by_type.Seasonal ?? 0} Seasonal, {scenario.eligible_facility_counts_by_type.Mobile ?? 0} Mobile.
            </p>
          </div>
          <div>
            <label htmlFor="engine-v2-map-measure" className="block text-sm font-semibold text-[#202833]">Map fill measure</label>
            <select id="engine-v2-map-measure" value={distanceKey}
              onChange={(event) => setDistanceKey(event.target.value as EngineV2DistanceKey)}
              className="mt-1 min-h-10 w-full rounded border border-[#B8C5CB] bg-white px-3 text-sm">
              <option value="network_path_distance_m">Network path distance (m)</option>
              <option value="network_distance_including_snap_connectors_m">Network distance including connectors (m)</option>
              {advancedData && <option value="engine_v3_nearest_network_path_distance_m">Engine v3 nearest network distance (m)</option>}
            </select>
            <p className="mt-1 text-xs text-[#596470]">The selected ZCTA can be changed by clicking a polygon or using the ZCTA selector below.</p>
          </div>
        </section>

        <section className="grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(300px,0.75fr)]">
          <div className="overflow-hidden rounded-lg border border-[#D8E1E5] bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E6EAED] px-4 py-3">
              <h3 className="font-semibold text-[#202833]">ZCTA distance map</h3>
              <span className="text-xs text-[#596470]">All distances shown in kilometres in the detail panel</span>
            </div>
            <div className="h-[48vh] min-h-[330px] max-h-[620px]">
              <Map
                initialViewState={{
                  longitude: (data.bounds[0][0] + data.bounds[1][0]) / 2,
                  latitude: (data.bounds[0][1] + data.bounds[1][1]) / 2,
                  zoom: 8.7,
                }}
                mapStyle={BASEMAP}
                keyboard
                interactiveLayerIds={['engine-v2-zcta-fill']}
                onClick={onMapClick}
                aria-label="Interactive Lucas County ZCTA network-distance map"
              >
                <NavigationControl position="top-right" showCompass={false} />
                <Source id="engine-v2-zcta-source" type="geojson" data={features as never}>
                  <Layer id="engine-v2-zcta-fill" type="fill" paint={{
                    'fill-color': fillExpression as never,
                    'fill-opacity': ['case', ['==', ['get', 'is_selected'], true], 0.92, 0.68] as never,
                  }} />
                  <Layer id="engine-v2-zcta-outline" type="line" paint={{
                    'line-color': lineColorExpression as never,
                    'line-width': ['case', ['==', ['get', 'is_selected'], true], 3, 1] as never,
                  }} />
                </Source>
              </Map>
            </div>
            <div className="border-t border-[#E6EAED] px-4 py-3">
              <div aria-label={`Legend for ${distanceKey === 'network_distance_including_snap_connectors_m' ? 'network distance including connectors' : 'network path distance'}`} className="flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-[#37424D]">
                <span className="font-semibold">Distance (m):</span>
                <LegendSwatch color="#E8F2F1" label="< 2,000" />
                <LegendSwatch color="#B8D7D3" label="2,000–3,999" />
                <LegendSwatch color="#82B7B1" label="4,000–5,999" />
                <LegendSwatch color="#4D8F8A" label="6,000–9,999" />
                <LegendSwatch color="#14545A" label="10,000+" />
                <LegendSwatch color="#B9C1C7" label="No data" />
                <LegendSwatch color="#D55E00" label="Selected ZCTA outline" />
              </div>
            </div>
          </div>

          <aside aria-label="ZCTA distance details" className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm">
            <label htmlFor="engine-v2-zcta" className="block text-sm font-semibold text-[#202833]">Inspect ZCTA</label>
            <select id="engine-v2-zcta" value={selectedZcta ?? ''}
              onChange={(event) => setSelectedZcta(event.target.value || null)}
              className="mt-1 min-h-10 w-full rounded border border-[#B8C5CB] bg-white px-3 text-sm">
              <option value="">Select a ZCTA</option>
              {rows.map((row) => <option key={row.zcta5} value={row.zcta5}>{row.zcta5}</option>)}
            </select>
            {selected ? (
              <div className="mt-4">
                <h3 className="text-lg font-semibold text-[#202833]">ZCTA {selected.zcta5}</h3>
                <p className="mt-1 text-xs text-[#596470]">Complete-ZCTA ACS population estimate: {selected.population_estimate.toLocaleString('en-US')}</p>
                <dl className="mt-3 divide-y divide-[#E6EAED] border-y border-[#E6EAED] text-sm">
                  <DistanceRow label="Straight-line to selected facility" value={selected.straight_line_distance_to_selected_facility_m} />
                  <DistanceRow label="Network path distance" value={selected.network_path_distance_m} />
                  <DistanceRow label="Origin + facility connectors" value={selected.snap_connector_distance_m} />
                  <DistanceRow label="Network including connectors" value={selected.network_distance_including_snap_connectors_m} />
                </dl>
                <div className="mt-3 space-y-1 text-sm text-[#37424D]">
                  <p><strong>Selected facility:</strong> {selected.network_nearest_facility_id ?? 'Not available'}</p>
                  <p><strong>Facility class:</strong> {selected.network_nearest_facility_location_type ?? 'Not available'}</p>
                  <p><strong>Origin snap:</strong> {selected.origin_snap_status ?? 'Not available'}{selected.origin_snap_distance_m == null ? '' : ` · ${formatDistance(selected.origin_snap_distance_m)}`}</p>
                  <p><strong>Facility snap:</strong> {selected.facility_snap_status ?? 'Not available'}{selected.facility_snap_distance_m == null ? '' : ` · ${formatDistance(selected.facility_snap_distance_m)}`}</p>
                </div>
                <InterpretationWarning zcta={selected.zcta5} data={data} />
                {advancedSelected && (
                  <section aria-label="Engine v3 expanded accessibility measures" className="mt-4 rounded-md border border-[#A9C9C5] bg-[#F0F6F5] p-3">
                    <h4 className="font-semibold text-[#202833]">Engine v3 · expanded network measures</h4>
                    <p className="mt-1 text-xs text-[#596470]">One HRSA facility record counts as one opportunity; it is not capacity.</p>
                    <dl className="mt-2 divide-y divide-[#D8E1E5] text-sm">
                      <DistanceRow label="Nearest facility network path" value={advancedSelected.nearest_network_path_distance_m} />
                    </dl>
                    <p className="mt-2 text-sm"><strong>Nearest facility:</strong> {advancedSelected.nearest_facility_id ?? 'Not available'} · {advancedSelected.nearest_facility_class ?? 'Class unavailable'}</p>
                    <ul className="mt-2 space-y-1 text-sm">
                      {Object.entries(advancedSelected.cumulative_facility_opportunities_within_m).map(([cutoff, count]) => (
                        <li key={cutoff}><strong>Facility records within {(Number(cutoff) / 1000).toFixed(1)} km:</strong> {count}</li>
                      ))}
                      {Object.entries(advancedSelected.hansen_count_potential_by_decay_scale_m).map(([scale, value]) => (
                        <li key={scale}><strong>Hansen-style count potential · {(Number(scale) / 1000).toFixed(1)} km decay scale:</strong> {value.toFixed(3)}</li>
                      ))}
                    </ul>
                    <p className="mt-2 text-xs leading-5 text-[#596470]">These are driving-network distance opportunities and count-based potential measures, not provider capacity, travel time, or verified healthcare access.</p>
                  </section>
                )}
              </div>
            ) : <p className="mt-4 text-sm text-[#596470]">Choose a study ZCTA to inspect available distances and facility metadata.</p>}
          </aside>
        </section>

        <section aria-label="Scenario summary" className="grid gap-3 sm:grid-cols-3">
          <SummaryCard label="Population-weighted network path" value={summaryPath} />
          <SummaryCard label="Population-weighted network + connectors" value={summaryConnector} />
          <SummaryCard label="Population-weighted straight-line to same selected facility" value={summaryStraight} />
        </section>

        <section aria-labelledby="engine-v3-title" className="rounded-lg border border-[#A9C9C5] bg-white p-4 shadow-sm sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.14em] text-[#17636A]">Optional precomputed extension</p>
              <h3 id="engine-v3-title" className="mt-1 font-serif text-xl text-[#202833]">Expanded accessibility measures · Engine v3.0.0</h3>
              <p className="mt-1 text-sm leading-6 text-[#454E5A]">Loads only the compact, precomputed Lucas County Engine v3 results after you choose to view them. No browser routing or network-edge data is loaded.</p>
            </div>
            {!advancedData && (
              <button type="button" onClick={loadAdvancedResults} disabled={advancedLoading} className="min-h-10 rounded-md bg-[#14545A] px-4 text-sm font-semibold text-white hover:bg-[#103F44] disabled:opacity-60">
                {advancedLoading ? 'Loading Engine v3 results…' : 'Load Engine v3 results'}
              </button>
            )}
          </div>
          {advancedError && <p role="alert" className="mt-3 rounded border border-red-300 bg-red-50 p-3 text-sm text-red-900">Engine v3 results could not be loaded: {advancedError}</p>}
          {advancedData && advancedScenario && (
            <div className="mt-4 space-y-3">
              <p className="break-all font-mono text-xs text-[#596470]">Run ID: {advancedData.run_id} · Generated {formatUtc(advancedData.generated_utc)}</p>
              <div className="flex flex-wrap gap-3 text-sm">
                <a className="font-medium text-[#14545A] underline" href={ENGINE_V3_REPORT_PATH}>Engine v3 run report</a>
                <a className="font-medium text-[#14545A] underline" href={ENGINE_V3_PROVENANCE_PATH}>Engine v3 provenance manifest</a>
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <ResearchMetricCard label="Population-weighted facility records within 5 km" value={advancedScenario.summary.population_weighted_facility_opportunities_within_m['5000']} digits={3} />
                <ResearchMetricCard label="Population-weighted Hansen-style potential · 5 km decay scale" value={advancedScenario.summary.population_weighted_hansen_count_potential['5000']} digits={3} />
                <ResearchMetricCard label="Population in ZCTAs with zero facility records within 5 km (%)" value={advancedScenario.summary.population_with_zero_facility_opportunities_within_m['5000']?.population_pct} digits={1} />
                <ResearchMetricCard label="Origin snap failures" value={advancedScenario.routing_diagnostics.origin_snap_failures} digits={0} />
              </div>
              <p className="text-sm leading-6 text-[#37424D]">
                Scenario: {advancedScenario.label} · {advancedScenario.eligible_facility_count} facility records · {advancedScenario.routing_diagnostics.origin_snapped_but_unreachable} snapped origins had no route within the {advancedData.method_settings.network_cost_cutoff_m / 1000} km routing cutoff · {advancedScenario.routing_diagnostics.facility_snap_failures} facilities failed snapping.
              </p>
              <p className="text-sm leading-6 text-[#37424D]">
                The zero-opportunity figure represents {advancedScenario.summary.population_with_zero_facility_opportunities_within_m['5000']?.population_estimate.toLocaleString('en-US') ?? 'an unavailable number of'} residents in complete ZCTAs with no included site record reachable within 5 km; it is an exploratory distance gap, not an underserved-area finding.
              </p>
              <ul className="list-disc space-y-1 pl-5 text-sm leading-6 text-[#37424D]">
                <li>Driving-network distances and facility-record counts only; a record is not a measure of provider capacity.</li>
                <li>The 2.5/5/10 km thresholds describe network-cost opportunities from ZCTA demand points; no spatial catchment polygons or travel-time isochrones are generated.</li>
                <li>Travel-time analysis and walking/cycling networks are unsupported by the archived graph and validated speed inputs.</li>
                <li>2SFCA/E2SFCA and capacity-adjusted results are not calculated because validated facility capacity and service-specific demand inputs are unavailable.</li>
              </ul>
            </div>
          )}
        </section>

        <section aria-labelledby="engine-v2-method-title" className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm sm:p-5">
          <h3 id="engine-v2-method-title" className="font-serif text-xl text-[#202833]">Methodology and limitations</h3>
          <ul className="mt-3 list-disc space-y-2 pl-5 text-sm leading-6 text-[#37424D]">
            <li>These are geographic distance measures, not travel-time estimates or proof of realized healthcare access, appointment availability, provider capacity, or service utilization.</li>
            <li>Network path distance follows the archived directed OSM road graph. Connector distances are straight-line approximations; they do not establish a traversable road or driveway connection.</li>
            <li>The 424,963 figure is the sum of 2023 ACS 5-year population estimates for the 26 complete ZCTAs, <strong>not Lucas County's population</strong>; three ZCTAs cross county boundaries.</li>
            <li>The local study-area polygons differ from official Census boundaries in some locations. The graph uses the archived original study-area coverage.</li>
            <li>The underlying raw OSM extract was not archived, limiting exact independent reproduction. This view displays precomputed results and does not run live analysis or routing.</li>
            <li>No 2SFCA/E2SFCA, travel-time, capacity-adjusted access, affordability, availability, or causal estimate is provided.</li>
          </ul>
        </section>
      </div>
    </ResearchFrame>
  );
}

function ResearchFrame({ children, onBack, backLabel }: { children: ReactNode; onBack: () => void; backLabel: string }) {
  return (
    <main className="absolute inset-x-0 bottom-0 top-[112px] overflow-y-auto bg-[#F7F8FA] px-3 py-3 sm:top-[68px] sm:px-5 sm:py-5">
      <div className="mx-auto mb-3 max-w-7xl">
        <button type="button" onClick={onBack} className="min-h-9 rounded border border-[#B8C5CB] bg-white px-3 text-sm font-medium text-[#14545A] hover:bg-[#EEF3F4]">
          ← {backLabel}
        </button>
      </div>
      {children}
    </main>
  );
}

function formatDistance(meters: number | null): string {
  return meters == null || !Number.isFinite(meters) ? 'Not available' : `${(meters / 1000).toFixed(2)} km`;
}

function formatUtc(value: string): string {
  const date = new Date(value);
  return Number.isFinite(date.getTime())
    ? date.toLocaleString('en-US', { timeZone: 'UTC', dateStyle: 'medium', timeStyle: 'short' }) + ' UTC'
    : 'Date unavailable';
}

function DistanceRow({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="flex items-start justify-between gap-2 py-2">
      <dt className="text-[#596470]">{label}</dt>
      <dd className="shrink-0 font-mono text-right text-[#202833]">{formatDistance(value)}</dd>
    </div>
  );
}

function SummaryCard({ label, value }: { label: string; value: number | null | undefined }) {
  return (
    <div className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm">
      <div className="text-xs font-semibold text-[#596470]">{label}</div>
      <div className="mt-1 font-mono text-xl font-semibold text-[#14545A]">{formatDistance(value ?? null)}</div>
      <div className="mt-1 text-xs text-[#596470]">Mean distance across reachable ZCTAs, weighted by complete-ZCTA ACS population estimates.</div>
    </div>
  );
}

function ResearchMetricCard({ label, value, digits }: { label: string; value: number | null | undefined; digits: number }) {
  return (
    <div className="rounded-lg border border-[#D8E1E5] bg-white p-4 shadow-sm">
      <div className="text-xs font-semibold text-[#596470]">{label}</div>
      <div className="mt-1 font-mono text-xl font-semibold text-[#14545A]">
        {value == null || !Number.isFinite(value) ? 'Not available' : value.toFixed(digits)}
      </div>
    </div>
  );
}

function LegendSwatch({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <span aria-hidden="true" className="inline-block h-3 w-4 rounded-sm border border-black/15" style={{ backgroundColor: color }} />
      {label}
    </span>
  );
}

function InterpretationWarning({ zcta, data }: { zcta: string; data: EngineV2ResearchData }) {
  if (zcta !== '43547' && zcta !== '43620' && zcta !== '43412') return null;
  const heading = zcta === '43547'
    ? 'Geography and distance caution'
    : zcta === '43620'
      ? 'Unstable distance ratio'
      : 'Unverified connector';
  const explanation = zcta === '43547'
    ? 'The large distance difference and substantial local-versus-official polygon mismatch warrant caution; the geometry mismatch is separate from the route difference.'
    : zcta === '43620'
      ? 'The origin and selected facility snap to the same location and the straight-line denominator is very small. Its ratio is unstable and should not be read as a standalone accessibility finding.'
      : 'The combined connector distance is substantial. Straight-line connectors are approximations, not verified traversable road or driveway connections.';
  return (
    <div role="note" className="mt-4 rounded-md border border-amber-400 bg-amber-50 p-3 text-sm text-amber-950">
      <h4 className="font-semibold">ZCTA {zcta}: {heading}</h4>
      <p className="mt-1">{explanation}</p>
      <p className="mt-2 text-xs leading-5">{data.warnings[zcta]}</p>
    </div>
  );
}

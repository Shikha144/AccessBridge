# AccessBridge technical architecture

## Scope

AccessBridge has two distinct execution paths:

1. The existing browser application presents the Phase 2 Lucas County research bundle and the broader production map.
2. The Python research package validates inputs, runs offline analyses, and writes versioned outputs. Selected outputs are copied into the frontend's public directory for static presentation.

The deployed Ohio research experience is not a live analytical API. The browser does not run network routing or recompute the research models. The Python package is an offline research pipeline, not a production web service.

## Components and data flow

```mermaid
flowchart LR
  subgraph Inputs["Versioned research inputs"]
    P2["Phase 2 source snapshot<br/>metrics, ZCTA geometry, manifest"]
    HRSA["HRSA source data<br/>separate December 15 prototype vintage"]
    ACS["ACS population estimates<br/>and provenance"]
    OSM["Archived directed OSM drive graph<br/>GeoPackage + checksums"]
  end

  subgraph Research["Offline Python research package"]
    Validate["Input validation<br/>identifiers, schemas, checksums"]
    V2["Engine v2<br/>edge-snapped shortest paths"]
    V3["Engine v3<br/>network opportunities and<br/>count-based decay potential"]
    Spatial["Spatial statistics<br/>PySAL / spreg"]
    ML["FairML and HealthPredict<br/>reusable methods + readiness gates"]
    Outputs["Versioned JSON, reports,<br/>and provenance manifests"]
  end

  subgraph Preparation["Static-artifact preparation"]
    Copy["Frontend preparation scripts<br/>validate and copy selected outputs"]
  end

  subgraph Browser["React / TypeScript frontend"]
    Shell["Application shell and<br/>research navigation"]
    Map["MapLibre / deck.gl<br/>existing map layers"]
    ResearchUI["Opt-in Engine v2/v3<br/>and methods dashboards"]
    Parse["Validated static JSON/GeoJSON<br/>loaders and ZCTA joins"]
  end

  P2 --> Validate
  HRSA --> Validate
  ACS --> Validate
  OSM --> Validate
  Validate --> V2
  V2 --> V3
  P2 --> Spatial
  V3 --> Spatial
  P2 --> ML
  Spatial --> Outputs
  V2 --> Outputs
  V3 --> Outputs
  ML --> Outputs
  Outputs --> Copy
  Copy --> Parse
  P2 --> Parse
  Parse --> ResearchUI
  Shell --> ResearchUI
  Shell --> Map
```

## Frontend

The frontend is a React 18, TypeScript, and Vite application. The main entry and application shell are in [`frontend/src/App.tsx`](../../frontend/src/App.tsx); shared state uses Zustand. The existing map is implemented with MapLibre GL JS and deck.gl, with PMTiles support in the frontend dependency set. Research navigation remains opt-in and shares the existing application shell rather than replacing the default map.

The Ohio research data loader in [`frontend/src/lib/researchData.ts`](../../frontend/src/lib/researchData.ts) fetches static metrics, ZCTA polygons, and a manifest, validates their identifiers and schemas, and joins records by five-digit ZCTA. Engine v2 and v3 use separate data loaders and versioned static artifacts. The methods dashboard reads precomputed spatial, FairML, and HealthPredict JSON and report files. No routing or statistical analysis is performed in the browser.

The existing production frontend is static-file oriented. [`frontend/src/lib/api.ts`](../../frontend/src/lib/api.ts) describes per-ZCTA detail shards as static files and identifies the `backend/` path as a development/test convenience rather than part of the production request path. Do not describe the application as having a live production REST backend.

## Python research and data flow

The isolated package in [`research/network_accessibility_prototype`](../../research/network_accessibility_prototype) provides CLI commands for the prototype analysis, Engine v2, Engine v3, spatial statistics, FairML assessment, and HealthPredict readiness. It validates local inputs, runs the methods, and writes run-specific result JSON, reports, and provenance manifests. Output directories refuse to overwrite an existing run.

- Engine v2 and v3 consume the checksummed local OSM drive graph and documented HRSA/ACS inputs. The archived graph is a directed `MultiDiGraph` in EPSG:26917; the original raw OSM extract is not archived.
- Spatial statistics joins the existing Phase 2 polygon indicators to Engine v3 outputs, checks the run identity and checksum, projects study polygons, then runs the area-level analysis.
- FairML and HealthPredict expose reusable analysis methods but gate empirical claims on valid labels, sample sizes, subgroup variables, and/or longitudinal observations. Current readiness outputs do not report fitted predictive or fairness results.
- Frontend preparation scripts select and validate research outputs before placing static copies in `frontend/public`. Original research outputs are not transformed in place.

The frozen Phase 2 snapshot `20261111T233311Z` and the later December 15 HRSA/network prototype inputs are separate data vintages. Engine v2/v3 and spatial run identifiers and input checksums are recorded in their respective manifests.

## API and deployment boundary

The research UI fetches static JSON, GeoJSON, and Markdown report files from the same origin. Research files are lazy/opt-in where implemented; the large network-edge GeoJSON is not required for normal research-view loading. Existing map and API behavior are independent of whether the optional research sections are selected.

The methods static-artifact path is intentional and not a broken reference: [`frontend/src/components/ResearchMethodsView.tsx`](../../frontend/src/components/ResearchMethodsView.tsx) requests `/research-methods-v2/...`; [`frontend/scripts/prepare-research-methods.mjs`](../../frontend/scripts/prepare-research-methods.mjs) defaults to `frontend/public/research-methods-v2/` and validates source run IDs and checksums before copying. An older, effectively empty `frontend/public/research-methods/` directory is not referenced by the current component or tests.

## Verified implementation references

- Frontend entry and view selection: [`frontend/src/App.tsx`](../../frontend/src/App.tsx), [`frontend/src/accessbridge/AccessBridgeApp.tsx`](../../frontend/src/accessbridge/AccessBridgeApp.tsx)
- Static Phase 2 loader and ZCTA validation: [`frontend/src/lib/researchData.ts`](../../frontend/src/lib/researchData.ts)
- Engine v2 data contract and schema checks: [`frontend/src/lib/engineV2Research.ts`](../../frontend/src/lib/engineV2Research.ts)
- Engine v3 data contract: [`frontend/src/lib/engineV3Research.ts`](../../frontend/src/lib/engineV3Research.ts)
- Research methods dashboard: [`frontend/src/components/ResearchMethodsView.tsx`](../../frontend/src/components/ResearchMethodsView.tsx)
- Network and spatial methods: [`research/network_accessibility_prototype/src/accessbridge_network_prototype/engine_v2/pipeline.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/engine_v2/pipeline.py), [`research/network_accessibility_prototype/src/accessbridge_network_prototype/spatial_statistics.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/spatial_statistics.py)
- CLI and reproducibility instructions: [`research/network_accessibility_prototype/src/accessbridge_network_prototype/cli.py`](../../research/network_accessibility_prototype/src/accessbridge_network_prototype/cli.py), [`research/network_accessibility_prototype/README.md`](../../research/network_accessibility_prototype/README.md)

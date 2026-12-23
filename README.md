# AccessBridge: Health Access Map

**An independent, reproducible geospatial and computational research project examining health-related and socioeconomic variation across Lucas County, Ohio.**

**Research areas:** Geospatial Computing · Graph Algorithms · Spatial Statistics · Data Science · Health Informatics

[Live Application](https://accessbridge-zuns.onrender.com) | [GitHub Repository](https://github.com/Shikha144/AccessBridge) | [Zenodo Research Snapshot](https://doi.org/10.5281/zenodo.24760559) | [ORCID](https://orcid.org/0009-0007-7255-3578)

---

## Overview

How do health-related and socioeconomic disadvantages vary geographically, and how can computational methods help characterize differences in geographic proximity to healthcare-related facilities?

AccessBridge explores these questions through a geospatial research framework integrating public health estimates, socioeconomic indicators, Census geography, and healthcare facility records.

The project began as an exploratory Lucas County, Ohio, research pilot using 2020 Census ZIP Code Tabulation Areas (ZCTAs). Subsequent development extended the framework with road-network graph analysis, spatial statistics, and additional computational validation.

The project combines:

- Public health and socioeconomic data integration.
- Geographic data processing and reproducible analytical pipelines.
- Haversine and road-network shortest-path distance calculations.
- Spatial autocorrelation and inequality analysis.
- Statistical modeling and interactive geographic visualization.

AccessBridge is an independent research project, not an official government health-equity ranking or a validated measure of individual healthcare access.

## Research Architecture

The system combines a research-processing pipeline with a web-based visualization interface.

| Component | Purpose |
|---|---|
| Data integration | Processes public health, ACS, HRSA, and Census geographic data |
| Geospatial processing | Handles ZCTA assignment, geographic identifiers, and spatial relationships |
| Network analysis | Represents road infrastructure as a graph and calculates shortest-path distances |
| Statistical analysis | Performs correlation, spatial autocorrelation, inequality, and regression analysis |
| Visualization | Presents geographic and analytical outputs through an interactive application |
| Reproducibility | Maintains research documentation, provenance information, and validation evidence |

The Python research workflows and application components are documented in the repository.

## Original Research Snapshot — November 2026

**Snapshot ID:** `20261111T233311Z`  
**Study area:** Lucas County, Ohio (FIPS 39095)  
**Geographic units:** 26 2020 Census ZCTAs

### Research question

How do selected health-related indicators, socioeconomic conditions, and geographic proximity to active, geocoded HRSA-listed records vary across ZCTAs assigned to Lucas County?

### Data sources

- CDC PLACES 2025 release.
- 2023 American Community Survey (ACS) 5-year estimates.
- 2020 Census ZCTA–County Relationship File and Census Gazetteer.
- HRSA Health Center Service Delivery and Look-Alike Sites records retrieved November 11, 2026.

ZCTAs were assigned to Lucas County using the national largest-land-area-overlap procedure. The analysis uses full ZCTA estimates rather than county-clipped estimates.

### Methods

- Construction of health-related and socioeconomic indicators using documented denominators.
- Haversine distance from ZCTA internal points to the nearest active, geocoded HRSA-listed record.
- Empirical midrank percentile normalization.
- Exploratory composite construction using health, socioeconomic, and geographic-proximity domains.
- Spearman rank correlations and leave-one-ZCTA-out sensitivity analysis.
- Alternative composite weighting and missing-income sensitivity analyses.

### Selected findings

| Indicator or association | Result |
|---|---:|
| Food insecurity range | 6.9–48.0% |
| Poverty and food insecurity | Spearman ρ = 0.953 |
| Income and food insecurity | Spearman ρ = −0.960 |
| Diabetes and food insecurity | Spearman ρ = 0.893 |
| Diabetes and high blood pressure | Spearman ρ = 0.957 |
| Proximity-led composite vs. published composite | Spearman ρ = 0.628 |

The original composite contains 25 ZCTAs because median household income is unavailable for ZCTA 43547.

These findings are exploratory ecological associations. They do not establish individual-level relationships or causal mechanisms.

## Subsequent Research Development — December 2026

Following the original research snapshot, I extended the computational framework through two separate research prototypes.

### 1. Engine v2: Road-network analysis

The Engine v2 prototype introduced road-network graph calculations to examine differences between straight-line and network-based geographic distances.

The December 15, 2026 prototype included:

- Road-network shortest-path calculations.
- Origin and facility snapping to the network.
- Connector-distance calculations.
- Network distances with connector adjustments.
- Facility-record classification and population-weighted summaries.

The prototype processed 41 facility records: 17 Permanent, 10 Seasonal, and 14 Mobile.

For ZCTA 43547, an example calculation produced a 17.67 km straight-line distance and a 23.11 km network distance to the selected facility, before connector adjustments.

The network prototype is a subsequent research development, not part of the November 2026 Zenodo snapshot.

### 2. Spatial-statistics prototype

The subsequent spatial-statistics work explored geographic clustering, inequality, and associations between health, socioeconomic, and facility-related indicators.

Selected results:

| Analysis | Result |
|---|---:|
| Global Moran's I | 0.618 |
| Moran's I permutation p-value | 0.001 |
| Diabetes and poverty | Spearman ρ = 0.872 |
| Population-weighted facility-record opportunity Gini | 0.655 |
| Exploratory OLS R² | 0.889 |

Global Moran's I used Queen-contiguity spatial weights with row standardization and 26 geographic units.

The OLS and spatial regression analyses are exploratory area-level models, not causal estimates. Local spatial p-values are unadjusted for multiple comparisons.

These December results belong to separate prototype runs and are not included in the original November Zenodo deposit or submitted manuscript.

## Validation and Reproducibility

I independently checked important computational components of the subsequent research workflows.

Validation included:

- Network-distance calculations, connector arithmetic, and disconnected-origin behavior.
- Population-weighted network-distance summaries against saved analytical outputs.
- Global Moran's I against independent calculations and PySAL using a synthetic Queen-contiguity fixture.
- Weighted Gini calculations using hand-checkable test cases.
- OLS coefficients, R², and residual spatial autocorrelation against independent NumPy calculations.

**All 12 targeted Engine v2 and spatial-statistics validation tests passed.**

The validation work supports the checked calculations; it does not establish that all data assumptions, network connections, or statistical modeling choices have been fully validated.

## Limitations

AccessBridge is an exploratory ecological research project. Important limitations include:

1. **Geographic aggregation:** The analysis uses only 26 ZCTAs. Some selected ZCTAs extend beyond Lucas County.
2. **Facility records:** Facility counts do not establish service capacity, availability, affordability, eligibility, appointment availability, or actual utilization.
3. **Network validation:** Real-world road-network connector traversability and the archived raw OSM extract remain incompletely verified.
4. **Spatial statistics:** Local spatial p-values are unadjusted for multiple comparisons. Alternative spatial-weight sensitivity analyses remain incomplete.
5. **Regression:** The models use a small geographic sample and require further diagnostics and sensitivity analysis.
6. **Data uncertainty:** Modeled health estimates, differing data vintages, and geographic aggregation introduce uncertainty.
7. **Composite assumptions:** The original index is researcher-created and is not a validated health-equity or resource-allocation measure.

The results should not be interpreted as individual healthcare access measurements, clinical predictions, or causal evidence.

## Research Documentation

Detailed technical documentation is available in the repository:

- [Technical Architecture](docs/research-portfolio/TECHNICAL_ARCHITECTURE.md) — system structure and research workflow.
- [Algorithms and Methods](docs/research-portfolio/ALGORITHMS_AND_METHODS.md) — computational methods and analytical assumptions.
- [Validation and Reproducibility](docs/research-portfolio/VALIDATION_AND_REPRODUCIBILITY.md) — independent checks, tests, provenance, and remaining limitations.
- [MSCS Research Summary](docs/research-portfolio/MSCS_RESEARCH_SUMMARY.md) — concise research and technical overview.

## Reproducibility and Data Availability

The original November 2026 research snapshot is archived on Zenodo:

**DOI:** https://doi.org/10.5281/zenodo.24760559

The record preserves the original research snapshot, code, documentation, figures, and supplementary outputs.

The original HRSA source file and facility-level records are not redistributed. Researchers seeking to reproduce the analysis may need to obtain the source data independently and comply with applicable data terms.

The December 2026 prototype development is separate from this archived snapshot. Its documentation and validation evidence are maintained in the GitHub repository.

## Technology and Methods

The project involves:

- Python-based research and analytical workflows.
- Geospatial data processing.
- Census and public health data integration.
- Graph-based shortest-path calculations.
- Haversine distance calculations.
- Spatial autocorrelation and spatial weights.
- Weighted inequality measures.
- Spearman correlation and regression analysis.
- Reproducibility documentation and validation testing.
- Interactive web-based geographic visualization.

Refer to the repository's source files and technical documentation for implementation details.

## AI Research Assistant

The application includes an optional AI assistant backed by a small FastAPI service. It reads the
same Lucas County indicator bundle and precomputed Engine v2/v3 accessibility results used by the
web application. Its tools retrieve ZCTA indicators, compare study areas, list nearby HRSA sites,
rank areas on existing measures, and explain the documented methods. Tool results and source
references are returned separately from the generated explanation; missing measures stay missing.

### Run locally

1. Copy `.env.example` to `.env`. The default `AI_PROVIDER=local` needs no paid model credential.
   OpenAI or Gemini can be selected explicitly for optional synthesis by setting `AI_PROVIDER`
   and the corresponding backend-only API key. Install backend dependencies with
   `python -m pip install -r backend/requirements.txt`. Provider keys are never exposed to Vite
   or included in API responses.
2. Ensure the current research bundles are available under `frontend/public/ohio-research/`,
   `frontend/public/research-engine-v2/`, and `frontend/public/research-engine-v3/`. The Ohio
   metrics and manifest are required; Engine v2/v3 results are optional and are reported as
   unavailable if absent.
3. If the verified HRSA CSV is provisioned, set `ACCESSBRIDGE_HRSA_INPUT_DIR` to its directory.
   Set `ACCESSBRIDGE_HRSA_MANIFEST` to the matching manifest filename in that directory. The
   December 15 prototype manifest remains `hrsa_source_manifest.json`; the separately identified
   backend source dated December 21, 2026 uses `hrsa_source_manifest_backend_2026-12-21.json`.
   Never pair a CSV with a manifest from another source vintage. The HRSA CSV is not committed or
   redistributed; provision the exact CSV separately and verify its size and SHA-256 against the
   selected manifest. Without a verified source file, the assistant uses the published Engine v2
   nearest-facility result when available and clearly marks the missing site metadata.
4. In one PowerShell terminal, install the small API dependency set and start FastAPI:

   ```powershell
   python -m pip install -r backend/requirements.txt
   python -m uvicorn backend.main:app --reload --port 8000
   ```

5. In another terminal, start the existing React application:

   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

   Vite proxies `/api` to `http://localhost:8000`. Open the URL printed by Vite and choose
   **AI Assistant** in the navigation.

### Online evidence retrieval

When local evidence is insufficient or a question asks for current/recent health research, the
backend can independently query the public CDC PLACES 2025 ZCTA dataset and PubMed E-utilities.
These source-specific HTTPS adapters do not require OpenAI/Gemini and do not replace pinned local
AccessBridge data. CDC results are identified as external, model-based ZCTA estimates with their
own vintage; publication results include PubMed links and dates when supplied by the source.
PubMed search records are discovery results, not a systematic review. External text is treated as
untrusted and is not allowed to create local calculations or citations.

`ONLINE_RETRIEVAL_ENABLED` defaults to `true`; `ONLINE_RETRIEVAL_TIMEOUT_SECONDS`,
`ONLINE_RETRIEVAL_CACHE_SECONDS`, and `ONLINE_RETRIEVAL_MAX_RESULTS` bound requests and cache
use. `NCBI_EMAIL` is an optional contact field. `NCBI_API_KEY` is optional for higher E-utilities
rates; normal use stays within NCBI's documented public limit. Retrieval failures are surfaced
alongside supported local results, and the assistant returns an evidence-insufficient answer when
neither local nor external sources support a response.

### Provision the HRSA CSV on Render Free

Render Free has an ephemeral runtime filesystem, so do not copy the HRSA CSV into a running
instance. For the backend-only December 21, 2026 source, keep the CSV outside ordinary Git history
and host that exact file at a fixed, versioned HTTPS asset URL (for example, one release asset or
object-store key for this source version). The versioned manifest remains the provenance record;
the asset URL is only a deployment transport URL. Do not set the asset URL to the mutable HRSA
source URL, and do not publish unrelated HRSA data.

In the Render service's Build Command, run provisioning after backend dependency installation:

```text
pip install -r backend/requirements.txt && python scripts/provision_hrsa_data.py
```

Set these service environment variables in Render. `ACCESSBRIDGE_HRSA_ASSET_URL` must be the
actual fixed asset URL you create; it is intentionally not specified in this repository. For a
public HTTPS asset URL, use a versioned path containing `2026-12-21` and leave the GitHub token
unset. For a private GitHub Release, set the asset URL to the GitHub API endpoint for that release
asset (`https://api.github.com/repos/Shikha144/AccessBridge/releases/assets/<asset-id>`) and set
`ACCESSBRIDGE_GITHUB_TOKEN` to a fine-grained token scoped to this repository with **Contents:
Read-only** permission. Keep the token out of the URL, source, and Build Command.

```text
ACCESSBRIDGE_HRSA_ASSET_URL=<fixed versioned HTTPS asset URL>
ACCESSBRIDGE_HRSA_INPUT_DIR=research/network_accessibility_prototype/inputs/lucas_county
ACCESSBRIDGE_HRSA_MANIFEST=hrsa_source_manifest_backend_2026-12-21.json
ACCESSBRIDGE_GITHUB_TOKEN=<fine-grained Contents read-only token; required only for private GitHub API assets>
```

The assistant's independent online retrieval uses the public CDC and NCBI endpoints when enabled;
it does not require an OpenAI or Gemini API key. Set `ONLINE_RETRIEVAL_ENABLED=false` to disable
external requests while preserving local research answers. The optional NCBI key and contact
email are backend-only.

The build script downloads to a temporary file, checks size, SHA-256, CSV header width, and record
count against the selected manifest, then atomically places the verified CSV in the build
filesystem. A missing asset or any mismatch fails the build. Render deploys the built filesystem
with the service, so the backend can validate the CSV against the same manifest at startup. The
script never logs the asset URL, token, or provider response body. For private GitHub assets it
uses the GitHub API's binary download endpoint and sends the token only in an Authorization
header. GitHub documents that this endpoint accepts an API asset URL and requires Contents
repository permission for fine-grained tokens. [GitHub release asset API](https://docs.github.com/en/rest/releases/assets#get-a-release-asset)

To make one live Gemini request, set `AI_PROVIDER=gemini`, `GEMINI_API_KEY` to your Google AI
Studio API key, and `GEMINI_MODEL=gemini-2.5-flash` in the root `.env`, then start or restart the
backend. With it running, send a request from PowerShell:

```powershell
Invoke-RestMethod -Uri http://localhost:8000/api/assistant/query -Method Post `
  -ContentType "application/json" `
  -Body (@{ query = "What healthcare access measures are available for ZCTA 43547?"; zcta_ids = @("43547") } | ConvertTo-Json)
```

The response includes the explanation, supporting data, source references, and disclaimer. Keep
the key in the backend `.env`; do not put it in a frontend `VITE_` variable or commit it.

For split deployments, deploy `backend.main:app` with
`python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`, set the selected provider's
backend key (`OPENAI_API_KEY` or `GEMINI_API_KEY`), `AI_PROVIDER`, and `ALLOWED_ORIGINS`, and build
the frontend with `VITE_API_BASE` set to the API origin. The
backend must have the generated AccessBridge bundles at their documented paths; mount or provide
the optional HRSA source files separately if facility names and coordinates are needed. Do not
place provider keys in any frontend environment variable. For an Nginx-hosted frontend and a
custom API hostname, add that HTTPS origin to the `connect-src` directive in
`frontend/nginx.conf` (Render-hosted `*.onrender.com` APIs are already allowed).

The assistant is a research aid, not clinical advice. Its ecological measures do not establish
individual access, causality, facility capacity, hours, appointments, eligibility, or service
availability. Straight-line proximity and road-network distance are distinct measures.

## Publication Status

Associated manuscript:

*Mapping health-related and socioeconomic variation across Lucas County, Ohio: an exploratory, reproducible ZCTA pilot.*

**Status:** Submitted to the *Ohio Journal of Public Health* (submission ID 7983). The manuscript has not yet been accepted or published.

The manuscript concerns the original research pilot; subsequent December prototype findings are separate research development.

## Author

**Shikha Sharma**  
Independent Researcher  
Ohio, USA

ORCID: [0009-0007-7255-3578](https://orcid.org/0009-0007-7255-3578)

Research interests: Geospatial computing, graph algorithms, spatial statistics, data science, health informatics, and reproducible computational research.

## License and Disclaimer

AccessBridge was independently designed and developed by the author. Original project code is distributed under the MIT License. Publicly available datasets from the CDC, U.S. Census Bureau, HRSA, and other sources retain their respective ownership, licensing, and usage terms.


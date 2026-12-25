# SportsNeurd System and Domain Design Specification

## Purpose and authority

This is the master specification for the active SportsNeurd application:
the Python/FastAPI service, its Keras model backend, and the separate
Next.js control UI. It records the current domain, data, API, and operational
contracts. Sport workflows remain independent of Keras through the model
backend interface.

The specification is split into focused documents:

1. [System and domain behavior](system-and-domain-spec.md) — architecture,
   sport schemas and data contracts, model lifecycle, training, simulation, and
   runtime configuration.
2. [Interfaces, persistence, and operations](interfaces-storage-operations-spec.md)
   — HTTP contracts, internal resource repositories, model artifact lifecycle,
   configuration, and error semantics.
3. [Verification and deployment](testing-and-migration-spec.md) — test layers,
   concrete guard-rail cases, acceptance gates, and deployment checks.

## Scope

The backend is a Python/FastAPI service with an independently deployable
Next.js control UI. The backend registers NCAA men's basketball, MLB, NFL,
college football (CFB), and NBA modules in one process. Data and model access
use in-process services backed by the configured filesystem; model records are
discovered from JSON manifests rather than a database index.

The service provides single and batch training, model lookup and evaluation,
tournament ranking simulations, process status/control, season-data downloads,
odds downloads, and predictions-schedule access. The active application has no
management-event repository or event-search API.

The sport-neutral core supplies shared dataset validation and assembly,
preprocessing, training/evaluation, batch execution, model persistence, and
ranking-simulation workflows. Each sport owns its ordered feature and output
class schema and its data parsing/canonicalization rules. The generic
workflows MUST use those schemas rather than hard-code sport dimensions.

In scope:

- maintain the extension pattern for NCAA men's basketball, MLB, NFL, CFB,
  and NBA;
- parse sport-specific season statistics, participants, aliases, and
  games-derived features where applicable;
- construct supervised training/evaluation datasets;
- build, train, evaluate, serialize, load, and run feed-forward classifiers;
- batch experimentation and persistence of qualifying trained networks;
- list and look up persisted networks;
- rank teams using eligible persisted networks;
- process status, cancellation, process management, configuration, logging,
  errors, persistence, and tests;
- season-data and odds download workflows, and schedule-backed predictions
  data access.

Out of scope:

- inventing missing season, participant, or properties data not included in
  this repository;
- shipping sports beyond the five currently registered modules.

The extension path for later sports remains in scope and MUST be exercised
through module-contract tests.

## Normative language

**MUST**, **MUST NOT**, **SHOULD**, and **MAY** are requirements, prohibitions,
recommendations, and options respectively.

## Active implementation

The generic services operate over sport-neutral season records and registered
sport schemas. NCAA, MLB, NFL, CFB, and NBA supply feature schemas and
sport-specific CSV/participant adapters. Training, batch training, evaluation,
model persistence, and tournament ranking are shared services. The Keras
backend is accessed through a narrow backend protocol.

Deployment data and aliases are external inputs. Data is read from
`<resource-root>/<SPORT>/data/`; models are stored below
`<resource-root>/Networks/<SPORT>/`. Tests use deterministic synthetic
fixtures rather than production datasets or credentials.

The active schemas define these input/output widths:

| Sport | Feature schema | Inputs | Output classes |
|---|---|---:|---:|
| NCAA men's basketball (`NCAABB`) | `ncaabb-season-v1` | 64 | 7 |
| MLB (`mlb`) | `mlb-season-v1` | 78 | 6 |
| NFL (`nfl`) | `nfl-season-v2` | 48 | 6 |
| College football (`cfb`) | `cfb-season-v1` | 62 | 6 |
| NBA (`nba`) | `nba-season-v2` | 51 | 6 |

Schema-declared years do not guarantee that deployment data exists. The
training-years endpoint returns years with required files that parse
successfully. Tournament years are discovered from directories containing
the sport's required season-stat files. Simulations score every team in those
files and return a ranking CSV. NFL and NBA season rows append home and away
win/loss ratios derived from Ball Don't Lie games files.

Preprocessing is fitted on training features, persisted with each qualifying
model, and reused for evaluation and inference. Run status is held in a
thread-safe in-process service until process exit or explicit dismissal; it is
not a durable event log. Tournament results are aggregated deterministically
in sorted model-ID order; optional multiprocessing workers return per-model
scores for parent-process aggregation.

The backend defaults to host `127.0.0.1` and scans ports 8287–8400, inclusive,
binding the first free port. The UI's default sport list is
`mlb,nfl,ncaabb,cfb,nba`; its default API base URL is `http://localhost`.

## High-level component map

```text
Next.js control UI
       | HTTP
FastAPI transport adapters
       |
application services
  /       |        \
domain  filesystem  Keras backend
          |
 configured season data and model artifacts
```

- **UI** provides run submission, predictions/analytics views, process
  discovery, run status, cancellation, logs, and shutdown controls.
- **API adapters** validate transport models, call application services, and
  map domain failures to HTTP responses. They do not implement model training
  or parse season CSVs.
- **Application services** coordinate training, batch execution, evaluation,
  ranking simulations, data/odds downloads, and process status.
- **Sport schemas and parsers** declare stable feature order and class order
  and parse each sport's external input files.
- **Filesystem repositories/providers** own dataset parsing/cache policy and
  model metadata/artifacts. They are called directly in-process; resources do
  not have HTTP repository controllers.
- **Keras backend** builds, trains, predicts, saves, and loads dense
  classifiers behind the model-backend interface.
- **Status service** reports active and completed process-local runs. Logs are
  separate from the status snapshot.

The application services MUST be testable with synthetic data and a fake ML
backend without starting an HTTP server or loading a real model. The Keras
backend and filesystem integrations are also exercised by integration and
end-to-end tests.

## Cross-cutting requirements

1. Feature order, class order, model preprocessing, and artifact format MUST be
   explicit and validated when models are loaded.
2. Training, evaluation, and inference MUST use the same ordered feature
   schema and persisted fitted preprocessor. Reject incompatible models/data
   rather than silently reorder, truncate, or fill unknown values.
3. Randomness MUST be seedable. Persist the seed and resolved architecture
   for each persisted model.
4. Numerical inputs, predictions, and metrics MUST be checked for finite
   values and valid ranges before persistence or scoring.
5. Filesystem paths MUST remain beneath configured roots; user-controlled path
   components MUST NOT escape those roots.
6. Model artifacts MUST be published atomically from the reader's perspective.
   A partial write MUST NOT be discoverable as a valid model.
7. Batch jobs MUST expose a correlation identifier and observable lifecycle
   state through status and logs. Cancellation MUST be checked at least once
   per training epoch and between batch iterations.
8. Errors MUST be explicit and actionable. Do not return an empty success
   response or empty model in place of a failed repository/backend operation.
9. Manage memory, native runtime resources, and repeated data I/O throughout
   training, evaluation, and simulation. Reuse valid parsed season data,
   release temporary model/backend resources promptly, and exercise sustained
   workloads for bounded resource usage.
10. User-visible behavior, including supported model option identifiers,
    metric definitions, normalization, smoothing, and available tournament
    years, MUST be covered by tests.
11. A running process MUST report its activity to the in-process status
    service. Status is code-reported, readable while a run is active, and
    process-local rather than a durable event history.

## Completion gates

An application change is complete when:

- relevant contracts in the linked specifications are implemented;
- the service and UI can be installed, built, and run in a clean environment;
- tests use synthetic, version-controlled data and need no production
  credentials, network service, or external dataset;
- sport schema, API contract, and end-to-end train/save/load/predict tests pass;
- data and model access use in-process repositories.

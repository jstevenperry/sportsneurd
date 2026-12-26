# Verification and Deployment Specification

This document defines the present test suite and deployment readiness checks
for the Python backend and UI. It is normative together
with [the master specification](design-spec.md).

## 1. Test principles

1. Tests MUST be deterministic, hermetic, and runnable without production
   credentials, external service processes, or untracked data files.
2. Check in small synthetic fixtures for all required CSV and tournament
   formats. Use fixed seeds and stable serialization.
3. Keep pure domain tests independent of HTTP frameworks, file systems, and ML
   libraries. Use in-memory repositories and a fake ML adapter for application
   orchestration tests.
4. Run filesystem/database and real ML-backend integration tests separately;
   they MUST be runnable in CI and have documented resource requirements.
5. Tests MUST cover every specified behavior and the regressions identified
   by the implementation contracts.
6. Assert exact values and output shapes where the specification defines them;
   do not substitute “request succeeded” for required semantic checks.
7. Identifiers chosen at code-generation time (types, functions, parameters,
   variables, fields, and persisted keys) MUST NOT collide with, shadow, or be
   ambiguous with similarly named members of the selected backend or its
   libraries, and MUST name what they actually hold. For example, a repository
   method that persists a model MUST NOT be named like a backend method that
   saves model weights, and a value scored on training data MUST NOT carry a name
   that suggests evaluation data.

## 2. Required test layers

### 2.1 Domain unit tests

Test at minimum:

- NCAA: all 64 feature names, order, and indices; seven output classes;
  labels 0 through 6; the intentional duplicate feature at index 21;
- MLB: all 78 feature values in order; six declared outputs; label bounds,
  team-name canonicalization, and batting/pitching/fielding merge behavior;
- NFL: all 48 feature values and source-column indices in order; six output
  classes; neither defense column 17 nor 20 appears in model inputs;
  participant labels and team canonicalization;
- CFB: all 62 feature values and source-column indices in order; six output
  classes and registered 2010–2026 season/training manifests;
- NBA: all 51 feature values and source-column indices in order; six output
  classes and registered 2008–2026 season/2008–2025 training manifests;
- numeric feature assembly, opponent values, aliases, and season/team joins;
- participant label validation, class bounds, and
  duplicate/unknown team behavior;
- train/evaluation disjointness and tournament-year eligibility, including the
  active default that excludes models whose evaluation years contain the
  tournament year;
- every supported network-layout algorithm (`HOUR_GLASS`, `TAPERED_TREE`,
  `USER_DEFINED`, `USER_DEFINED_RAND`): the parameter-validation matrix
  (missing algorithm, missing `networkLayout` or `numberOfHiddenLayers`,
  `numberOfHiddenLayers < 3`, ignored parameter combinations, `I < O`),
  exact worked-example shapes for `H` of 3, 4, 5, 7, and 20, the drawn-value
  bounds for `P`, `N`, and `F`, seed determinism, malformed user layouts,
  overflow, and zero/negative widths;
- feature normalizers, fitted-state round trip, constant columns, NaN/infinity,
  missing data, and reuse of training-fitted state for evaluation and
  inference;
- class prediction (`argmax`) and tie behavior, sport-sized confusion
  matrices, accuracy/precision/recall/F1, macro averaging, zero-division
  handling, composite score, and stable CSV formatting;
- progress reporting: default 10% cadence, `reportingInterval` override and
  validation, milestone/stop/final-epoch printing only, no printing driven by
  `networkEvaluationIndex`, and no effect on stopping;
- unknown JSON request properties are ignored and never cause an error;
- every `400` response explains the cause (missing field, bad value, rule
  violation) in `message` and `details`, never echoes submitted
  values, and produces a server warning log with correlation ID;
- resource-base layout and missing-file errors that include the resolved path;
- early stopping (`1 - recall < maxNetworkError`, with recall measured on the
  **training data**) separately from the accuracy performance threshold
  (measured on the evaluation data) and save decision, including threshold
  equality and cases where accuracy and composite fall on opposite sides; the
  evaluation data is scored once, only after early stopping, and never when the epoch limit is
  exhausted; below-threshold
  completion returns no model and retains no model after the request;
- NCAA training smoothing defaults off and evaluation smoothing defaults on;
  when enabled, exact added multiplicities
  for classes 1–6 (1, 3, 7, 15, 31, 63) plus the original sample, with no
  unintended mutation of source rows;
- NFL smoothing training defaults off and evaluation defaults on; when enabled,
  one extra row for labels
  3–5, with independent training/evaluation settings;
- CFB smoothing uses the same multiplicities as NFL; NBA smoothing uses
  multiplicities `(1, 2, 4, 8, 14, 14)` for labels 0–5; MLB has no
  configured smoothing multiplicities;
- NFL ranking-only output, registered usable years, eligibility, scoring,
  aggregation, tie ordering, and CSV formatting;
- NCAA tournament distance scoring, score aggregation, ranking order/ties, output
  CSV header `Rank,Team Name,Tournament Score,Average Tournament Score`, and eligibility filtering;
- run-status start/activity/end transitions, concurrent runs, in-memory retention,
  dismissal, cancellation, and outcome precedence (cancelled versus failed).

Property-based or table-driven tests SHOULD cover broad valid/invalid ranges
for numerical inputs and layouts, in addition to the concrete boundary cases.

### 2.2 Data/repository tests

Use temporary roots and synthetic fixtures to verify:

- NCAA basic and advanced season formats have exactly 38 and 34 fields per
  data row, respectively, and support two header rows;
- participant format has exactly two fields and one header row;
- NFL offense and defense files have 28 fields per data row and two header
  rows; participant files have two fields and one header row;
- blank and whitespace-only numeric season statistics in every NCAA, MLB, and NFL
  input file become zero for training, evaluation, and inference; malformed or
  non-finite nonblank numbers, missing team names, and blank participant
  labels are rejected;
- NCAA training and evaluation warn and exclude unmatched teams and
  participants only in affected years, while tournament inference rejects
  incomplete joins and an empty training dataset fails;
- NCAA training and evaluation select only each year's tournament participants
  before parsing season statistics and ignore nonparticipant join and numeric
  errors; aliases are applied before selection;
- blank lines, quoted commas, CRLF/LF, whitespace, malformed numbers, short
  and long rows, duplicate teams, duplicate years, and empty files are either
  handled according to the parser contract or rejected with file/year/line/
  column diagnostics;
- NCAA supported year enumeration matches the active explicit manifest
  (season years 2009–2018 and 2020–2025; training years 2010–2018 and
  2020–2025) and never invents missing 2019 data;
- NFL season directories and manifests for 2009–2023, training manifests through
  2026, participant filename and year-specific availability, canonical aliases,
  percent parsing,
  complete offense/defense joins, and unsupported/missing years;
- CSV fixtures use synthetic team names and values while covering documented
  paths, header skipping without name validation, data widths, parsing rules,
  and field-level structure;
- alias resolution is deterministic and independent of row order, supports
  multiple aliases per team and shared aliases across rows (for example one
  team with three historical names), skips leading `#` comment lines, rejects
  two season records resolving to one team, and reports unknown aliases and
  missing alias files with the resolved path;
- resource paths reject absolute paths, `..`, symlink escapes, unsupported
  extensions, and invalid identifiers;
- parsed-data caches return equivalent values, are thread-safe, and obey
  documented invalidation/TTL/capacity semantics;
- repeated requests reuse unchanged season and participant data without
  re-reading or re-parsing file contents; source or alias changes invalidate
  the affected entries, and missing or malformed changed files fail explicitly;
- concurrent cache access never publishes partial entries or changes another
  request's immutable data; capacity and eviction are exercised;
- repository and integration tests MUST use small synthetic fixtures and MUST
  not require external production datasets;
- model save/load preserves model identity, network report, manifest, preprocessing,
  and predictions; corrupted, truncated, unsupported-version, and mismatched
  identity artifacts fail explicitly;
- write failure leaves no discoverable partial model;
- model and JSON files use exactly `Networks/<SPORT>/<uuid>.model.keras` and
  `Networks/<SPORT>/<uuid>.json`, with uppercase sport codes; test sport
  isolation, collision handling, incomplete pairs, and discovery of networks
  from the JSON manifests;
- status snapshots are atomic and concurrent, retain finished runs until
  dismissed or process exit, and reject dismissal/cancellation as specified.

### 2.3 ML-backend conformance and integration

For every selected backend, run the same adapter contract for all sport
schemas:

- build the requested architecture and report exact input/output shapes;
- reject invalid shapes and unsupported options explicitly;
- fixed seed yields repeatable initialization and training within documented
  numerical tolerances;
- one epoch consumes only the supplied training rows; cancellation is checked
  at epoch boundaries;
- prediction returns finite scores with shape `(row_count, sport_class_count)`
  and that sport's stable class order; probabilities, if exposed, are valid
  and sum to one within tolerance;
- save/load round trip reproduces predictions within backend-specific
  tolerances and verifies backend/version compatibility;
- fitted preprocessing is not refit by evaluation, tournament, or prediction
  calls;
- empty, malformed, NaN, and infinite inputs produce typed failures, not
  success-shaped outputs.

Real-backend end-to-end tests MUST train on a tiny deterministic synthetic
dataset, evaluate on the separate evaluation examples, save, reload in a fresh adapter
instance, and predict. They MUST assert dimensions, finite metrics, manifest
completeness, and prediction agreement within an explicitly configured tolerance.
Do not assert that a random model meets a high performance threshold; test
threshold logic with a controlled fake backend and test numeric metrics with
known labels/predictions.

Run representative repeated training, evaluation, and tournament workloads
with the real backend in an isolated process. Measure process memory and,
where available, native resource counts such as macOS Mach ports after
warm-up and during ordinary execution. Check for sustained growth with
documented workload sizes and thresholds, and verify cleanup on success,
failure, and cancellation. Instrumentation MUST release its own resources.
Tests that force collection before every measurement MUST NOT be the sole
evidence for peak or between-collection behavior. Compare optimized backend
operations with a reference path for equivalent model outputs and training
behavior within documented numerical tolerances.

### 2.4 Application service tests

Use fake repositories and a fake backend to cover:

- valid training success, early-stop success, max-epoch completion below
  threshold, invalid request, repository failure, backend failure, and
  cancellation;
- persisted-model listing and lookup, atomic persistence of qualifying
  training results, and assertions that below-threshold results return an unsaved
  training report with all the run's metrics and confusion matrices (and no descriptor/model) and retain
  no model after the request;
- no evaluation data influencing fitted preprocessing or training updates, and
  no evaluation-data prediction before early stopping is reached;
- reusable inputs are built once at their appropriate workload boundary, and
  temporary model handles are released after batch iterations and tournament
  model scoring, including skipped and failed attempts;
- batch start, each iteration, final summary counts distinguishing training
  target failures from evaluation rejections, per-iteration failure policy,
  cancellation during or before the next iteration, deterministic results despite completion
  order, and parent/per-iteration correlation IDs;
- tournament scoring of multiple valid models, filtering of ineligible or
  corrupt models (including models whose training or evaluation years contain
  the tournament year, overlapping year sets, and missing year metadata, plus
  the evaluation-year allow switch; ineligibility decided from metadata before
  any model load; explicit failure when no network remains), duplicate-ID behavior, stable ranking, and no data races;
- invalid tournament-data row widths, required values, or team joins
  fail the request before any model prediction; no partial ranking is returned;
- process status starts and ends each training/simulation run and records
  activity and outcome, including exceptions before model creation.

Run sport-extension contract tests against NCAABB, MLB, NFL, CFB, and NBA, and against a
synthetic sport module whose feature width, class count, data parser, and
supported years differ from those modules. Verify each can register, train/evaluate
through shared workflows, persist and reload a sport-bound model, and reject
loading that model through another sport module. These tests MUST require no
sport-name conditionals in generic training, evaluation, model storage, or
status services. Verify optional capabilities (such as tournament
participation) can be absent without breaking unrelated workflows.

### 2.5 HTTP contract tests

Run the API adapter against an in-process server or framework test client.
Assert route methods/paths, query/body names, JSON serialization, status
codes, content types, stable error schemas, and status side effects for every
route in the interface specification.

Additional required checks:

- resource and model data access uses in-process repositories;
- the five registered sport routes (NCAABB, MLB, NFL, CFB, NBA), admin
  download/odds routes, health routes, status routes, and prediction schedule
  remain reachable under the active application;
- configuring a UI sport subset controls offered sports and does not disable
  routes registered by the backend; the backend currently registers all five
  sport modules in one application.
- descriptor input/output snapshots contain JSON field names and types;
- UUID, enum, year, and numeric validation map to `400`; unknown resources map
  to the specified `404`/empty compatibility choice; persistence/backend failures
  never return success-shaped bodies;
- batch returns `202` with an ID that exists before work can finish and starts
  a status run with that same ID;
- simulation output is byte-for-byte stable for deterministic fixture data
  and matches the formatting specified for its sport/plugin;
- malformed tournament input returns an error before inference and never
  returns partial picks;
- status filtering is not a route feature; snapshots expose all active and
  finished runs in start-order for the process.
- error messages contain no stack trace, local absolute path, credential, or
  raw model bytes.

### 2.6 End-to-end and deployment checks

In a clean environment:

1. install/build from documented instructions;
2. run unit and integration test suites;
3. start with fixture data and temporary writable storage;
4. verify liveness/readiness and all health requirements;
5. train, evaluate, persist, restart, reload, and run a tournament simulation;
6. run a batch and query `/status` until it reaches `IDLE`;
7. verify resource/model dependencies and storage are available in the
   unified deployment;
8. verify shutdown leaves no partial artifact and follows the configured
   batch drain/cancellation policy.

### 2.7 UI contract tests

The Next.js UI tests MUST verify:

- the default configured sport list includes MLB, NFL, NCAABB, CFB, and NBA;
- process discovery scans the configured port range and distinguishes
  SportsNeurd responses from unknown ports;
- start-run forms generate the active route and JSON body, including
  simulation `{tournamentYear}` and download/odds-download query parameters;
- status polling renders run state, activity, progress, outcomes, request
  metadata, data locations, ranking text, and download/odds-run controls;
- prediction views acquire a worker, fetch the schedule, submit one
  `{tournamentYear}` simulation, display `X-Networks-Used`, and release the lease;
- dismissal/cancellation/shutdown calls use the active status endpoints and
  handle `204`, `202`, `409`, `404`, and network errors;
- metadata-driven training fields, aliases, enum choices, required-field
  marking, and unknown/optional fields agree with the backend metadata route;
- ranking and prediction output download formatting and deterministic filename
  behavior remain stable.

## 3. Golden fixtures and comparison protocol

Create version-controlled fixtures containing:

- a tiny season CSV for each season-stat schema, with at least two teams and
  deliberately distinct opponent values;
- MLB batting, pitching, and fielding season CSV fixtures plus participant
  rows that cover all observed victory labels and the two canonical aliases;
- NFL offense and defense CSV fixtures with distinct values in each selected
  and ignored column, participant rows for labels 0–5, both Washington
  aliases, and a deterministic ranking fixture;
- aliases including a team with several alternate names, a shared alias, and one ambiguous/invalid case;
- NCAA participant rows for all seven labels, plus MLB rows covering every
  valid observed label; include malformed and duplicate cases for both;
- a training/evaluation split with disjoint years and a tournament fixture;
- a ranking output fixture;
- known targets and predictions for a hand-computed confusion matrix;
- network descriptors for every layout and important option boundary;
- status snapshots and tied timestamps for concurrent training, simulation,
  download, and odds-download runs.

For deterministic behavior, record the runtime version/build and
configuration that generated each golden output. Compare the active
implementation with:

- parsed rows and exact feature vector values/order;
- architecture widths and normalized configuration;
- confusion matrix and metric definitions;
- tournament eligibility, per-model score, aggregate ranking, ties, and CSV;
- descriptor wire JSON and status snapshot schema.

Never compare stochastic training weights or claim model-score equivalence merely
because both implementations use the same seed. Different runtimes, kernels,
initializers, and optimizer implementations can yield different weights.
Compare deterministic data transformations and controlled predictions first;
then measure model-level agreement over repeated seeds and report tolerance and
distribution. The train-only normalization rule is expected to change
evaluation and tournament results and MUST be measured separately, not
hidden by recalibrating the fixture.

If a golden case cannot be generated, record
the failing input, observed exception/ambiguity, and expected behavior defined
by this specification. Do not fabricate an expected output.

## 4. Operational verification sequence

1. **Inventory deployment inputs.** Record the resource root, aliases,
    participant files, tournament/odds data, model artifacts, configuration,
    credentials, and worker/process settings. Do not infer missing files or
    invent empty datasets.
2. **Run the active fixture suite.** Require sport schemas and synthetic CSV
    fixtures for NCAA, MLB, NFL, CFB, and NBA to pass before release.
3. **Verify artifact discovery.** Discover only complete
    `<uuid>.json` plus `<uuid>.model.keras` pairs under `Networks/<SPORT>/`.
    Existing zip archives and descriptor-index files are not loaded by the active
    application.
4. **Verify repository and backend changes.** Add filesystem and real Keras tests,
    fake-backend orchestration tests, and a conformance suite.
5. **Verify process and UI integration.** Run API, worker, status, download,
    prediction, and Next.js tests against the registered routes and services.
6. **Validate model availability.** Retrain artifacts whose stored weights are
    not compatible with the active Keras backend. Compare deterministic
    transformations and measured metric distributions; do not claim stochastic
    weight equivalence.
7. **Complete deployment checks.** Back up source data and model artifacts,
    validate readiness with fixture or copy data, and perform smoke tests before
    normal traffic.

## 5. Production readiness

The application is ready for production only when all checks pass:

- all domain, parser, repository, API, backend-conformance, and end-to-end
  required tests pass in CI;
- the synthetic alternate sport completes extension-contract tests with
  different input/output dimensions and without changes to generic workflows;
- all 64 feature positions and seven classes are asserted by golden fixtures;
- no train/evaluation split leakage or inference-time preprocessor refit is
  detected by explicit tests;
- all model artifacts are reloadable and self-describing, with atomic failure
  behavior tested;
- status snapshots match their documented semantics under concurrent active and
  finished runs;
- NCAA, MLB, NFL, CFB, NBA, admin, status, health, and prediction API
  snapshots/errors match the contracts in the
  interface specification;
- deterministic simulation output matches the specified fixtures;
- startup, readiness, bounded concurrency, and graceful shutdown
  are demonstrated in a clean deployment environment;
- any observed comparison differences are measured and documented alongside
  expected behavior and test coverage.

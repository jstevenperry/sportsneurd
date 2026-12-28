# Interfaces, Persistence, and Operations Specification

This document defines the externally visible interfaces and internal
repository/operational contracts. It is normative together with
[the master specification](design-spec.md).

## 1. HTTP surface

The routes in this section define the five registered sport APIs (NCAA
basketball, MLB, NFL, college football, and NBA) plus shared status,
prediction, download, health, and process-management operations. They do not constrain
the framework to these sports: a later sport module MAY register its own
versioned API adapter under a sport-specific route family, reusing application
services and the module's registered schema. Sport-specific transport code
MUST remain at the API boundary and MUST NOT introduce sport-name branches
into generic training, persistence, or event services.

### 1.1 Route policy

The application exposes the NCAA basketball, MLB, NFL, college football, NBA,
and shared status/download/prediction APIs.
Season data, properties, templates, and network artifacts use in-process
repositories and services. Networks are discovered from their JSON manifests.

The API MUST preserve the route spelling and JSON field names specified
below. The handler MUST return a stable error body and status code; do not
expose stack traces or backend internals.

### 1.2 NCAA basketball routes

| Method and path | Request | Successful response | Required semantics |
|---|---|---|---|
| `GET /ncaabb/networks` | None | `200`, persisted descriptor array | Return metadata only, not weights; sort deterministically. |
| `GET /ncaabb/networks/summary` | None | `200`, summary object | Summarize the persisted descriptors without loading any model. Returns `sport`, `totalNetworks`, and four arrays sorted ascending: `networksByTrainingYear` and `networksByEvaluationYear` (`{year, networkCount}`; a network counts once for each distinct year it contains) and `networksByTrainingYears` and `networksByEvaluationYears` (`{years, networkCount}`; networks grouped by their exact set of years, so `[2016, 2017, 2022]` and `[2016, 2017, 2022, 2023]` are different groups). Declared before `/networks/{networkId}` so `summary` is not parsed as an ID. |
| `GET /ncaabb/networks/{networkId}` | UUID path segment | `200`, descriptor or empty result | Read only from persistent repository. Invalid UUID is `400`; unknown ID returns an empty optional result with `200`. |
| `POST /ncaabb/networks` | Network descriptor JSON | `200`, persisted trained descriptor or unsaved training report | Run one training request synchronously. Return the descriptor when the model is persisted after meeting the evaluation accuracy threshold; otherwise return the unsaved training report (§1.5 below), so every run reports its metrics, and retain no model. Invalid parameters are `400`; backend/repository failure is `500`. Do not report a model success when training failed. |
| `POST /ncaabb/networks/batch` | Network descriptor with positive `numberOfBatchIterations` | `202`, accepted descriptor containing `batchTrainingRunId` | Assign the correlation/job ID before queuing work. The response MUST NOT race generation of the ID. Progress and terminal state are discoverable through `GET /status` (§1.8). |
| `POST /ncaabb/simulations` | `{ "tournamentYear": integer }` | `200`, ranking CSV body with an `X-Networks-Used` header (count of networks actually scored, excluding dropped ones) | Select all complete, persisted networks for the sport, reject absent/unknown years and invalid tournament data, and emit in-process status activity. The HTTP field `networkIds` is not accepted; unknown JSON properties are ignored. |
| `GET /ncaabb/tournamentYears` | None | `200`, array of integer years | Return each year that has complete season data under `SPORTSNEURD_RESOURCE_ROOT`. |
| `GET /ncaabb/trainingYears` | None | `200`, integer array | Return years declared by the NCAA participant manifest that have usable labels and matching season inputs. |
| `GET /ncaabb/evaluate/networks/{networkId}/{evaluationYear}` | UUID and integer year | `200`, evaluated descriptor | Evaluate persisted or otherwise accessible model on the requested year, using the model's training-fitted preprocessor. Unknown model/year is `404`/`400`; invalid evaluation is an explicit error. |

The active HTTP simulation request is exactly `{ "tournamentYear": integer }`.
The service internally deduplicates and sorts discovered network IDs before
aggregation. The simulation response is text; the output format is determined
by the selected plugin and is identified by `Content-Type`.

Networks whose training or evaluation year lists include `tournamentYear` (or
whose year sets overlap or are missing) are skipped and contribute nothing to
the result. The active tournament service excludes evaluation-year matches by
default; there is no HTTP or environment setting for this policy. If no eligible network
remains the request fails with an explicit "no valid networks available"
message. Eligibility is decided from each network's metadata file before any
network is loaded.
### 1.3 MLB routes

The current MLB controller uses the same generic service operations under
`/mlb`, with the MLB module's 78-input, six-output schema. It does not expose
the NCAA evaluation route.

| Method and path | Request | Successful response | Required semantics |
|---|---|---|---|
| `GET /mlb/networks` | None | `200`, persisted descriptor array | List persisted metadata only. |
| `GET /mlb/networks/summary` | None | `200`, summary object | Summarize the persisted descriptors without loading any model. Returns `sport`, `totalNetworks`, and four arrays sorted ascending: `networksByTrainingYear` and `networksByEvaluationYear` (`{year, networkCount}`; a network counts once for each distinct year it contains) and `networksByTrainingYears` and `networksByEvaluationYears` (`{years, networkCount}`; networks grouped by their exact set of years, so `[2016, 2017, 2022]` and `[2016, 2017, 2022, 2023]` are different groups). Declared before `/networks/{networkId}` so `summary` is not parsed as an ID. |
| `GET /mlb/networks/{networkId}` | UUID path segment | `200`, descriptor or empty result | Read only from persistent repository; unknown ID is empty optional with `200`. |
| `POST /mlb/networks` | Network descriptor JSON | `200`, persisted trained descriptor or unsaved training report | Train one model using MLB features and six declared outputs. Return the descriptor when the model is persisted after meeting the evaluation accuracy threshold; otherwise return the unsaved training report and retain no model. |
| `POST /mlb/simulations` | `{ "tournamentYear": integer }` | `200`, ranking text with an `X-Networks-Used` header (count of networks actually scored, excluding dropped ones) | Select all complete persisted MLB networks and use the ranking plugin for a registered tournament year; unknown JSON properties are ignored. |
| `GET /mlb/tournamentYears` | None | `200`, array of integer years | Return each year that has complete season data under `SPORTSNEURD_RESOURCE_ROOT`. |
| `GET /mlb/trainingYears` | None | `200`, integer array | Return years declared by the MLB participant manifest that have usable labels and matching season inputs. |
| `POST /mlb/networks/batch` | Descriptor with positive `numberOfBatchIterations` | `202`, accepted descriptor | Queue the batch and assign its correlation/job ID before work starts. |

The MLB DTO does not add a different wire schema. The same
descriptor compatibility rules below apply, but the server resolves dimensions
to 78 inputs and six outputs from the MLB module and rejects any mismatch.

### 1.4 NFL routes

The NFL API uses the shared training, evaluation, model, batch, and tournament
services with the NFL module's 48-input, six-output schema. Training performs
evaluation using the requested evaluation years; no separate NFL evaluation
HTTP route is required.

| Method and path | Request | Success | Behavior |
|---|---|---|---|
| `GET /nfl/networks` | None | `200`, persisted descriptor array | List metadata without loading models. |
| `GET /nfl/networks/summary` | None | `200`, summary object | Same summary shape and ordering as `/mlb/networks/summary`; declare before the ID route. |
| `GET /nfl/networks/{networkId}` | UUID path segment | `200`, descriptor or empty result | Persisted lookup; unknown ID returns the empty optional. |
| `POST /nfl/networks` | Network descriptor JSON | `200`, persisted descriptor or unsaved training report | Run training and evaluation with the shared threshold and reporting rules. |
| `POST /nfl/networks/batch` | Descriptor with positive `numberOfBatchIterations` | `202`, accepted descriptor | Assign a correlation/job ID before queueing. |
| `POST /nfl/simulations` | `{ "tournamentYear": integer }` | `200`, ranking CSV with an `X-Networks-Used` header (count of networks actually scored, excluding dropped ones) | Select all complete persisted NFL networks and use the registered ranking contract; reject invalid requests. |
| `GET /nfl/tournamentYears` | None | `200`, array of integer years | Return each year that has complete NFL season data under `SPORTSNEURD_RESOURCE_ROOT`. |
| `GET /nfl/trainingYears` | None | `200`, integer array | Return usable NFL participant years with matching season data. |

NFL accepts the same training descriptor shape and validation rules as the
other sports. Its identifiers and model manifests bind it to the NFL schema.

### 1.4.1 College football and NBA routes

The active application also registers college-football and NBA sport modules
under `/cfb` and `/nba`. They use the same generic network, batch, simulation,
tournament-year, training-year, summary, and metadata routes documented above.
They do not add separate evaluation HTTP routes.

| Sport | Schema | Season/training evidence |
|---|---|---|
| CFB | 62 inputs and six outputs (`0`–`5`) | season and training manifests are registered for 2010–2026 |
| NBA | 51 inputs and six outputs (`0`–`5`) | season years 2008–2026; training manifest 2008–2025 |

The UI exposes CFB and NBA as configured sports by default. The active
service builds these modules without sport-name branches in generic training
or persistence code.

### 1.5 Network descriptor wire model

The compatibility JSON model MUST recognize these fields. Fields
marked runtime/result are typically populated by the service; request
validation MUST distinguish caller-controlled values from server-owned values.

| Field | Meaning |
|---|---|
| `networkId` | UUID identity assigned before a model is trained. |
| `numberOfInputs`, `numberOfOutputs` | Resolved dimensions; NCAA is 64 and 7, MLB is 78 and 6, NFL is 48 and 6, CFB is 62 and 6, and NBA is 51 and 6. The selected sport module owns these values. |
| `yearsToTrainNetwork`, `yearsToEvaluateNetwork` | Explicit disjoint year lists. |
| `networkLayout` | `x`-separated full layout. Required for `USER_DEFINED[_RAND]`; ignored for `HOUR_GLASS` and `TAPERED_TREE`. In the descriptor, the resolved layout. |
| `activationFunction`, `outputLayerActivation` | Hidden and output activation identifiers. |
| `lossFunction`, `outputLayerLossFunction` | General and output loss identifiers. |
| `numberOfEpochs`, `maxNumberOfTrainingEpochs`, `networkEvaluationIndex`, `maxNetworkError`, `epochStatsIndexCount` | Runtime training controls and observed result count. |
| `reportingInterval` (training request only, optional) | Positive integer epoch cadence for console progress lines; does not affect stopping. Default is every 10% of `maxNumberOfTrainingEpochs`. Invalid (zero/negative) values are rejected as `400`. |
| `weightInit`, `updater`, `learningRuleLearningRate`, `l2RegularizationLambda` | Request/model construction and optimizer parameters. The persisted report also exposes `beta1DecayScaleValue` as the compatibility value `0.9`; it is not an HTTP request control. |
| `normalizer` | Feature preprocessing choice; artifact also stores fitted state. |
| `seed` | Optional integer. Omission selects a random integer from 0 through 1,099,511,627,776 inclusive for a single run and independently for each batch iteration. An explicit single-run seed is used directly; batch iteration seeds are the supplied seed plus the 1-based iteration number. Record the resolved seed. |
| `shuffle` | Optional boolean, default `false`; when true, shuffle training rows each epoch using the resolved seed. |
| `smoothTrainingData`, `smoothEvaluationData` | Optional independent booleans; override configured defaults for the corresponding dataset. Persist both resolved values in the model manifest. |
| `networkType` | Sport/model type; NCAA value is `NCAABB`. |
| `whenTrained` | UTC date-time string format `yyyy-MM-dd HH:mm:ss` in the network report. The manifest's `createdAt` field is an offset-bearing ISO UTC timestamp. |
| `networkSaved` | Whether artifact persistence completed. |
| `realNetworkAccuracy` | Mean of accuracy, precision, recall, and F1, on 0–1 scale. |
| `networkAccuracy`, `networkPrecision`, `networkRecall`, `networkF1Score` | Metrics on the evaluation data, each on 0–1 scale. They exist only when training reached `maxNetworkError` and the evaluation phase ran. |
| `trainingError` | `1 - recall`, scored on the **training data**, at the epoch where training stopped. This is the value compared with `maxNetworkError`. It is stored with the model and never recomputed: re-evaluating a model on another year updates the evaluation metrics but leaves `trainingError` unchanged. |
| `networkPerformanceThreshold` | Request threshold, percent in `[0, 100]`, default `51`. Response reports emit `networkThreshold` and `networkPerformanceThreshold` with the resolved value. |
| `networkStructureAlgorithm`, `numberOfHiddenLayers` | `networkStructureAlgorithm` is required (`HOUR_GLASS`, `TAPERED_TREE`, `USER_DEFINED`, `USER_DEFINED_RAND`; no default). `numberOfHiddenLayers` defaults to `11` when omitted and is `>= 3` for `HOUR_GLASS` and `TAPERED_TREE`, ignored for the `USER_DEFINED` algorithms. Violations return `400`. |
| `numberOfBatchIterations`, `batchTrainingRunId` | Batch size and correlation ID. |
| `confusionMatrixCsv` | Stable confusion-matrix CSV (header `Actual\Predicted,<classes>`, one row per actual class) scored on the **evaluation data**. |
| `trainingAccuracy`, `trainingPrecision`, `trainingRecall`, `trainingF1Score`, `realTrainingAccuracy`, `trainingConfusionMatrixCsv` | The same metrics and confusion matrix scored on the **training data** at the epoch where training stopped (`trainingError = 1 - trainingRecall`). |

Additional DTO fields and constraints:

- `realNetworkAccuracy` is derived from the four metric fields; never accept a
  contradictory client value as authoritative.
- The HTTP request accepts only `networkPerformanceThreshold`. If omitted, the
  DTO default is `51`; JSON `null` resolves to `SPORTSNEURD_PERFORMANCE_THRESHOLD`
  (`AppSettings.performance_threshold`, default `70`). Responses emit the
  resolved value in both threshold fields.
- `whenTrained` is a UTC `yyyy-MM-dd HH:mm:ss` string in the network report.
  It intentionally has no offset; the separate manifest `createdAt` field is
  an offset-bearing ISO UTC timestamp.
- Server-generated outputs include UUIDs, resolved dimensions/layout, metrics,
  timestamp, training epoch count, training error, and saved state.
- Reject negative/duplicate/out-of-range years, train/evaluation overlap,
  dimensions inconsistent with the schema, invalid enum names, non-finite
  numbers, probability values outside their valid range, and incompatible
  activation/loss/output combinations.

### 1.6 Active administration and process API

The active application does not expose `/management`, management-event search,
or management-event statistics routes. Run lifecycle is available through
`/status`, server logs, and the health/process routes below.

| Method and path | Request/query | Successful response |
|---|---|---|
| `POST /admin/downloads` | `sport`, `season` (`ALL` or comma-separated seasons) | `202`, accepted download job |
| `GET /admin/downloads/{jobId}` | job ID | `200`, download job status |
| `POST /admin/odds/downloads` | `sport` | `200`, odds download outcome |
| `GET /{sport}/predictions/schedule` | `lookbackDays` (default `7`) | `200`, prediction schedule, tournament year, games, and odds metadata |
| `GET /health/live` | None | `200`, `{"status":"UP"}` |
| `GET /health/ready` | None | `200` when the model directory is writable; `503` otherwise |
| `POST /status/shutdown` | None | `202` or `409` while an active run is present |

Odds downloads request the DraftKings `h2h` and `spreads` markets. Each
prediction schedule game includes `h2h` moneyline prices and `spreads` points
for the home and away teams, with available outcome links. Each market uses the
newest saved snapshot that contains it; a missing market is `null`. The
predictions tables and HTML export show moneyline, spread, and network score
for each team. A missing moneyline or spread is displayed as `--`.

### 1.7 Error mapping

At minimum, map:

- malformed JSON, invalid schema/enum/path UUID, invalid request parameters,
  impossible year combinations, or missing required filters → `400`;
- unknown model or missing required file → `404`;
- unsupported artifact/backend format → an explicit client or server error
  according to whether the caller supplied the invalid format;
- storage corruption, read/write failure, model load/predict failure, or
  unexpected implementation failure → `500`;
- accepted asynchronous batch → `202`;
- newly created durable resource/event → `201` where the corresponding route
  creates it.

Response bodies MUST have a stable machine-readable `code` and `message`, a
`correlationId`, and a `details` array. `details` is empty when no
field-level problem applies. Log
internal exceptions with correlation IDs. Do not include secrets, raw
credentials, stack traces, or large model bytes in client error messages.

Every `400` MUST tell the caller why. The error body carries `code`,
`message`, `correlationId`, and, for request-body or parameter validation
failures, a `details` array with one entry per problem: `field` (the JSON
property name as the client sent it, with a dotted path for nested values) and
`message` (a human-readable reason, for example `Field required` or `numberOfHiddenLayers of at least
3 is required for TAPERED_TREE`). `details` MUST NOT echo submitted values. The
top-level `message` summarizes the first problem so that clients showing only
`message` still see the cause. Every `400` MUST also be logged on the server at
warning level with the HTTP method, path, correlation ID, and the same field
and reason list, and MUST NOT log request bodies or submitted values.
Unknown JSON request properties MUST be ignored, not rejected, so callers can
"comment out" a parameter by renaming it (for example
`"networkLayout-ignored"`); an ignored property is never an error and never
changes behavior.

### 1.8 Process status, networks metadata, port binding, and CORS

Each SportsNet process binds one port (§3.3) and reports its activity through
the routes below.

| Method and path | Request | Successful response | Required semantics |
|---|---|---|---|
| `GET /status` | None | `200`, status object with `port` and `runs` | Return every run that this process has started, in start order. Simulation runs include their ranking text in `result`. Batch training runs include `estimatedRemainingSeconds` (null until 10 iterations complete). Every run includes `requestBody` (the request metadata, or null) and `dataLocations`. Batch and single training runs report the sport's root data directory holding season and tournament files. Simulation runs report the directory for the requested `tournamentYear`. Empty when no provider exposes one. |
| `GET /status/metrics` | None | `200`, process metrics | Present only on manager or worker processes. The route is not authenticated; it reports the sampled OS process, not host-wide CPU or aggregate worker usage. |
| `GET /status/logs` | `offset` (default `0`, bytes) | `200`, `{text, offset}` | Present only on worker processes. The route is unauthenticated and incrementally reads the worker's captured stdout/stderr log from a UTF-8 character boundary. `offset` outside the log or at a continuation byte returns `422`. |
| `DELETE /status/runs/{correlationId}` | None | `204` | Remove a finished run and its `result` from memory. Return `409` while the run is active and `404` if no run has that correlation ID. |
| `POST /status/runs/{correlationId}/cancel` | None | `202` | Request cancellation of an active batch training, simulation, download, or odds-download run. A batch run stops at the next safe boundary. A simulation stops before scoring the next network and reports `CANCELLED`. Return `409` if the correlation ID is not an active supported run. |
| `POST /manager/workers/acquire` | Optional JSON body | `200`, `{port, leaseId, leaseSeconds}` | Exposed only by a manager process. Reaps exited workers, reserves an idle worker, or starts a worker and waits for its ready lease. Returns `503` if worker acquisition fails. This external route has no HTTP authentication. |
| `POST /manager/workers/{port}/release` | `{leaseId}` | `200`, `{status:"released"}` | Exposed only by a manager process. Calls the matching worker's authenticated internal release endpoint. Unknown worker/lease returns `409`; worker communication failure returns `503`; an invalid port returns `422`. |
| `POST /manager/workers/{port}/renew` | `{leaseId}` | `200`, `{status:"renewed"}` | Exposed only by a manager process. Calls the matching worker's authenticated internal renew endpoint. Unknown worker/lease returns `409`; worker communication failure returns `503`; an invalid port returns `422`. |
| `GET /{sport}/networks/metadata` | None | `200`, object with `fields` array | Return one object with a `fields` list. Declare before `/{sport}/networks/{networkId}`. |

The `/status` response gains process-role fields only for manager/worker
processes: `role` is `manager` or `worker`, `managerId` identifies the owning
manager (and is `null` where no environment identity is available), and `pid`
is the OS process ID. Ordinary standalone processes omit `role`, `managerId`,
and `pid`.

Managed-worker control routes:

| Method and path | Request | Successful response | Required semantics |
|---|---|---|---|
| `POST /_worker/ready` | `X-Worker-Token` | `200`, `{leaseId}` | Worker startup handshake. Converts the startup reservation into a normal lease, or returns an existing usable startup lease; `409` if startup is no longer reservable. |
| `POST /_worker/acquire` | `X-Worker-Token` | `200`, `{leaseId}` | Reserve an idle worker. `409` if already leased, busy, draining, stopping, or active. |
| `POST /_worker/release` | `X-Worker-Token`, `{leaseId}` | `200`, `{status:"released"}` | Release a matching reservation. `409` for an unknown/expired lease. |
| `POST /_worker/renew` | `X-Worker-Token`, `{leaseId}` | `200`, `{status:"renewed"}` | Renew a matching reservation for the configured lease deadline. `409` for an unknown/expired lease or while draining. |
| `POST /_worker/drain` | `X-Worker-Token` | `200`, `{status:"draining"}` | Mark the worker as draining; it does not accept new work and is not renewed. |

Each internal `/_worker/*` route requires the process's
`X-Worker-Token` header. A missing or mismatched token is `403`. These routes
are control-plane routes, distinct from the public unauthenticated
`/status`, `/status/metrics`, and `/status/logs` routes.

The manager reaps exited worker processes and starts additional workers on
`/manager/workers/acquire` when no worker can be reserved. It owns an internally
generated manager ID and connects to workers using inherited socket/log
descriptors and worker control tokens. Manager and worker leases remain separate
from run cancellation: lease release/renew affects which process may accept
work, not the `/status/runs/{correlationId}/cancel` operation.

Status object fields (camelCase; times in epoch milliseconds):

- `port`: the bound port.
- `runs`: a list of run objects, in start order. The list is empty when no run
  has started.
- `startedAtMillis`: the process's status-service start time.
- `role`, `managerId`, and `pid`: present only for managed manager/worker
  processes, as described above.

Process metrics fields:

- `cpuSeconds`: process CPU time (`time.process_time()`), in seconds.
- `sampledAt`: process monotonic clock value, in seconds.
- `cpuCount`: logical CPU count.
- `memoryBytes`: sampled RSS for this process.
- `systemMemoryBytes`: total host physical memory.
- `threads`: thread count for this process.
- `uptimeSeconds`: seconds since this process started.
- `diskReadBytes`, `diskWriteBytes`: cumulative per-process disk I/O byte
  counters, or `null` when unavailable.

The UI may derive process CPU utilization from the change in `cpuSeconds`
divided by the change in `sampledAt`; this is not returned as a backend CPU
percentage and is never host-wide or worker-total usage. The UI also derives
disk read and write rates in MiB/s from the change in each byte counter over
the sample interval. These rates show disk activity, not time spent waiting.

Run object fields:

- `state`: `RUNNING` while the run is active, otherwise `IDLE`.
- `runType`: `SINGLE_TRAINING`, `BATCH_TRAINING`, `SIMULATION`,
  `DOWNLOAD`, `ODDS_DOWNLOAD`, or `null`.
- `sport`, `correlationId`, `startedAtMillis`, and `endedAtMillis`
  (`null` while running).
- `activity`: the current phase name.
- `progress`: `{"current", "total", "percent"}`, or `null` when the total is
  unknown. `percent` is `current × 100 ÷ total`, rounded to two decimal places.
- `outcome`: `COMPLETED`, `FAILED`, `CANCELLED`, or `null` while running.

Status rules:

- Status is held in memory for the life of the process. It is not written to
  disk.
- Finished runs remain in `runs` until explicitly dismissed or until the process
  exits. Dismissing a finished run also removes its stored simulation result.
- Each run is identified by its `correlationId`. Concurrent runs each keep their
  own activity, progress, and outcome.
- A process with no run returns `port` set and `runs` as an empty list.
- The sport is set when a run starts, from the request.
- Run start, each activity change, and run end are reported by the code. Status
  MUST NOT be derived from logs or management events.
- A cancelled batch run reports `CANCELLED`, unless an iteration also failed,
  in which case it reports `FAILED`.

Phases by run type:

| Run type | Phases |
|---|---|
| `SINGLE_TRAINING` | `training`, `evaluating`, `results`. Progress is `null`. |
| `BATCH_TRAINING` | `training` for each iteration, with progress `iteration` of `iterations`; then `summarizing`. |
| `SIMULATION` | `filtering` (progress `null`); `scoring` with progress `network` of `total networks`; then `ranking`. |
| `DOWNLOAD` / `ODDS_DOWNLOAD` | Service-specific activity and progress are reported by the download services. |

Status cancellation also accepts active download and odds-download run IDs.
A completed or unknown ID is rejected, while the exact active run determines
the cancellation result.

Managed-process polling and idle behavior:

- Manager and worker applications run a monitor every `0.5` seconds. The manager
  reap operation removes exited workers; the worker stop check is applied by
  the same monitor.
- `/status/metrics` and `/status/logs` are observability reads and do not count
  as worker work reservations or route activity.
- A worker may stop itself only when it is not already stopping, handling a
  request, or performing status-reported or extra activity.
- A worker that is not draining must also be unleased and remain idle for the
  configured `SPORTSNEURD_WORKER_IDLE_MINUTES` period (default `5` minutes).
  A draining worker stops when its active work and requests finish, even if a
  lease remains.
- Lease deadlines are separate from idle shutdown: an existing startup or
  work lease expires only when no request or active/extra activity remains and
  the current time reaches the later of the lease deadline and the last
  activity-end time plus `SPORTSNEURD_WORKER_LEASE_SECONDS` (startup leases
  have at least a 120-second deadline). Renewal extends the lease deadline.
- `/status/shutdown` on a worker is also subject to lifecycle state and does
  not shut down a reserved or active worker.

Metadata rules:

- Each entry in `fields` has `name` (the snake_case Python field name), `alias`
  (the camelCase JSON key), `type`, `required`, and `default`.
- The list is generated from the request DTOs, not maintained by hand. It
  includes the batch request fields (training fields included) and the
  simulation request fields.

Port binding:

- At startup, bind the first free TCP port from `SPORTSNEURD_PORT_START` to
  `SPORTSNEURD_PORT_END`, inclusive. Log the bound port.
- If no port is free, stop startup with a clear error.

CORS:

- Allowed origins come from `SPORTSNEURD_CORS_ALLOWED_ORIGINS`. The
  default is `http://localhost:3000`.
- Allowed methods are `GET`, `POST`, `DELETE`, and `OPTIONS`. Allowed request
  headers are `Content-Type` and `X-Worker-Lease`. `X-Networks-Used` is exposed
  to browser callers.
- A request from an origin not in the list receives no
  `Access-Control-Allow-Origin` header.

## 2. Internal repositories (no resource REST API)

### 2.1 Resource/data repository

Required in-process capabilities:

- fetch UTF-8 text and parsed CSV by safe relative resource key;
- provide a sport-neutral repository contract, with each sport module
  supplying its data-file layout, parser, aliases, participant data where
  applicable, and supported-year manifest;
- read optional sport-specific tournament game/result templates and
  runtime properties through that module's registered configuration;
- enumerate or validate supported years from the registered module's
  explicit manifest;
- cache validated parsed season and participant data for reuse by repeated
  training, evaluation, and tournament requests, with defined invalidation
  and thread-safety;
- distinguish missing files from malformed files and report source path,
  year, line, and column.

Paths MUST be constructed from validated sport/year/file identifiers and
resolved beneath configured read roots. Reject absolute paths, `..`, symbolic
link escapes, and unsupported extensions. A missing file MUST NOT be converted
to a fabricated empty matrix or `"NO DATA"` sentinel for internal consumers.

Cache entries MUST be keyed by sport, year, and any input or parsing context
that changes their contents. Reuse unchanged entries without re-reading or
re-parsing season and participant file contents. Detect changes to every
relevant source, including aliases, and invalidate or replace affected entries;
missing or malformed changed sources MUST produce explicit errors rather than
stale success. Make cached records immutable or protect them against mutation.
Enforce an explicit capacity or other bound and a concurrency-safe loading and
eviction policy; do not allow readers to observe partially loaded data.

### 2.2 Model repository and artifact index

Required methods are equivalent to:

- `persist_model(qualified model) -> network report` (the name is illustrative; it MUST differ from the backend's weight-saving method);
- `load(id) -> report + backend model + preprocessor`;
- `get_network(sport, id)`;
- `list_networks(sport)` and `list_all_networks()`, both reading JSON manifests from the resource directory.

The repository contains persisted models only. Training models that do not
meet the evaluation accuracy threshold are discarded after their outcome is
recorded; they MUST NOT be returned or retained after the training request.

There is no model index or rebuild step. Discovery is performed by scanning the
resource directory, so networks are always current with the files on disk.

Each artifact MUST include:

- artifact format and schema version;
- model UUID, sport/type, resolved architecture, and model input/output shape;
  (the manifest field is `networkReport`);
- backend name/version and required runtime compatibility;
- feature schema version and ordered feature names/hash;
- output class order;
- preprocessing type and fitted parameters;
- training/evaluation years and random seed;
- resolved optimizer/activation/loss/initializer/regularization values;
- evaluation metrics, the training-data `trainingError`, stopping reason,
  threshold decision, timestamps, and source application version.

Store the model at `SPORTSNEURD_RESOURCE_ROOT/Networks/<SPORT>/<uuid>.model.keras`
and the per-model JSON network report/manifest at
`SPORTSNEURD_RESOURCE_ROOT/Networks/<SPORT>/<uuid>.json`, where `SPORT` is the
uppercase sport code.
The JSON contains the complete network report as well as the manifest fields above.
Write both to temporary paths, fsync where supported, validate the model by
reloading, then publish the model and finally the JSON as the completion
marker, without overwriting existing files. Incomplete pairs MUST remain
undiscoverable. Model lookup by sport and UUID MUST verify that artifact
identity matches its manifest.

Existing zip archives with an embedded `network.parameters` descriptor and
separate JSON indexes are not discoverable or loadable by the active
application. They remain outside the active artifact contract.

### 2.3 Settings store

The active Python backend keeps application settings and the two API keys
(`SPORTSNEURD_THEODDSAPI_KEY`, `BALLDONTLIE_API_TOKEN`) in a local SQLite
database. The default path is `~/Library/Application Support/SportsNeurd/settings.db`;
`SPORTSNEURD_SETTINGS_DB` overrides it.

Each value resolves in this order:

1. The environment variable, when set and non-empty.
2. The settings database row, when present.
3. The built-in `AppSettings` default.

A required value with no source fails startup with a message that names the
missing key. The admin routes `GET /admin/settings` and `PUT /admin/settings/{key}`
read and write the database. A saved value is used by the running process from the next read. Settings that
the code reads only at startup take effect after a manager restart.

### 2.4 Event repository

The active Python backend has no management-event repository or event SQLite
database implementation. It does not expose event insertion, search, statistics,
or `/management` routes. Event-storage references from other implementations
are not part of the active behavior.

The authoritative run-history view is the process-local `StatusService`, held
in memory and discarded on process exit. Server logs are the only persistent
text record; they are not converted into a management event store.

## 3. Operational requirements

### 3.1 Configuration

The defaults are port 8287 and NCAA URI `/ncaabb`. The unified runtime uses
in-process resource repositories and a process-local status store; it does not
implement a management-event store.

Use environment variables, a validated configuration file, or both. Required
operational settings include:

- bind address, port range (`SPORTSNEURD_PORT_START`, default 8287;
  `SPORTSNEURD_PORT_END`, default 8400), CORS allowed origins
  (`SPORTSNEURD_CORS_ALLOWED_ORIGINS`, default `http://localhost:3000`), and
  allowed request/body sizes;
- resource read root and model artifact root;
- active sport and explicit enabled tournament plugin registry;
- cache TTL/capacity and parsed-data cache policy;
- training/batch work limits, kill switch/cancellation, worker/concurrency
  limits, and random-seed policy;
- network structure algorithms, activations, losses, optimizers, normalizer,
  weight initialization, L2, learning rate, epoch limits/evaluation
  interval, error/performance thresholds;
- smoothing flags and evaluation-year prediction policy;
- logging level/format and health/readiness behavior.
- routine HTTP access logs are configurable independently of training logs.
  `SPORTSNEURD_ACCESS_LOG_LEVEL` accepts `DEBUG` or `INFO`; filtering converts
  uvicorn INFO records to DEBUG while `DEBUG` suppresses routine access output
  by default according to the configured log level.

Configuration MUST be validated at startup and exposed in a redacted
diagnostic form. Secrets MUST come from a secret provider/environment and MUST
never be logged. Config fields that affect a model or batch MUST be copied into
its model manifest or run status snapshot where applicable. No code path may assume that a missing list-valued
setting contains element zero.

### 3.2 Execution and concurrency

Training is CPU/GPU-expensive and MUST NOT run on an unbounded web request
thread pool. Single-request training may be synchronous if bounded and
explicitly configured; batch training MUST use a bounded job executor or
worker. The application MUST enforce:

- maximum active training jobs;
- maximum examples, epochs, batch iterations, and request payload size;
- cancellation and graceful shutdown semantics;
- per-job correlation/log context;
- deterministic aggregation independent of worker completion order.

Model objects and fitted preprocessors MUST be immutable after publication or
protected during inference. Shared model caches MUST be bounded/thread-safe.
Do not share mutable training model state between concurrent jobs.

Execution MUST bound unnecessary memory, file I/O, and native resources for
training, evaluation, and tournament workloads. Release temporary models,
arrays, handles, and backend resources at the end of their useful lifetime,
including on errors and cancellation. Apply runtime-specific cleanup at
appropriate iteration or model boundaries without invalidating concurrent
operations. Avoid unbounded intermediate collections, repeated input
reconstruction, and repeated parsing of unchanged season data.

Monitor process memory and, where supported, operating-system resource counts
such as open handles or macOS Mach ports during representative sustained
workloads. Document the selected measurements, thresholds, and workload.
Distinguish live-object retention from native allocator reuse; reclamation of
objects does not guarantee an immediate reduction in resident memory.

### 3.3 Health, startup, and shutdown

Startup MUST bind the first free port in the configured range, inclusive, and
log the bound port. If no port is free, startup MUST fail visibly.

Startup MUST fail visibly if required configuration is invalid, an enabled
plugin references missing required data, or model storage is unusable.
Large datasets may load lazily, but readiness MUST not claim availability
before the required dependencies are usable.

Provide a liveness check that does not trigger model training or full dataset
loads and a readiness check covering configuration and writable model storage.
Graceful shutdown MUST stop accepting new batches, request
cancellation or drain according to a configured deadline, and leave artifacts
atomic.

### 3.4 Logging and observability

Log structured records with timestamp, severity, component, correlation ID,
sport, model ID, batch iteration, and elapsed time where applicable. Do not log
full model binaries, sensitive runtime config, or
entire large CSV rows. Metrics SHOULD cover active/queued jobs, duration,
success/failure/stopping reasons, models persisted, repository errors, cache
size/evictions, and tournament models skipped.

Training progress and the single post-training evaluation line are operator
output as defined under "Progress reporting" in the system and domain spec;
they use the locked terminology (training loss/error/accuracy versus evaluation
metrics) and MUST NOT print on every epoch unless the configured interval says
so.

## 4. Compatibility contract

The application MUST follow these contracts consistently across all sport
applications:

1. Unknown `GET /ncaabb/networks/{id}` returns `200` with the empty optional
   result. Invalid UUID input remains `400`.
2. `networkPerformanceThreshold` is the only accepted threshold input in the
   active DTO. If omitted, its DTO default is `51`; explicit JSON `null`
   resolves to `SPORTSNEURD_PERFORMANCE_THRESHOLD`, whose application default
   is `70`. The request does not expose `beta1DecayScaleValue` or other
   unimplemented optimizer fields.
   Return both `networkPerformanceThreshold` and `networkThreshold` with the
   resolved value for persisted/unsaved reports where the report shape includes
   threshold fields.
   Model artifacts use the application's internal format.
3. If training completes without meeting both the early-stop condition
   (training-data error below `maxNetworkError`) and the performance threshold
   (evaluation accuracy × 100), the single-training endpoint returns
   `200` with an unsaved training report (`networkSaved: false`) carrying
   `networkId`, `networkType`, `stopReason`, `numberOfEpochs`, the thresholds,
   the year sets, `elapsedTimeMillis`, `trainingError`, and every
   training-data metric (including `trainingConfusionMatrixCsv`), plus, only
   if the evaluation phase ran, every evaluation-data metric (including
   `confusionMatrixCsv`). If `maxNetworkError` was never reached, the
   evaluation data is never scored and the evaluation metrics are absent.
   Record the internal outcome distinctly from failure. A persisted descriptor
   is returned only for a model persisted after meeting both conditions; no
   model is retained otherwise.
4. Active run lifecycle is process-local. It is not written to SQLite or a
   management-event API.
5. Tournament simulations for all five registered sports produce rankings
   using the available season data.
6. Preserve the configured defaults: training smoothing off and evaluation
   smoothing on, unless a request overrides one independently. Preserve
   smoothing multiplicities when enabled and ranking CSV header, precision,
   and tie policy documented in the domain specification. Ranking ties sort by canonical
   team name ascending. Model prediction ties select the lowest class index.
7. Run lifecycle and process status are owned by the unified app; no separate
   management service or event database is active.

The route/schema snapshots, artifact manifests, and test fixtures MUST encode
these contracts.

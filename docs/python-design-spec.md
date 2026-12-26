# Python and Keras Application Design Specification

## 1. Purpose, authority, and scope

This document describes the active Sportsneurd Python application and its Keras
backend. It is a Python implementation profile for:

- [the language- and framework-independent design](design-spec.md);
- [system and domain behavior](system-and-domain-spec.md);
- [interfaces, persistence, and operations](interfaces-storage-operations-spec.md);
- [verification](testing-and-migration-spec.md).

Those documents define domain and interface contracts. This document records
the active Python libraries, package boundaries, and runtime behavior. Java
application material is not an authority for Python runtime behavior.

The application:

- runs as one FastAPI service with NCAA men's basketball (`ncaabb`), MLB,
  NFL, college football (`cfb`), and NBA (`nba`) route families;
- uses Keras for model construction, training, inference, and persistence;
- reads sport data and saves models through filesystem adapters;
- tracks process runs in memory, with optional managed worker processes;
- uses deterministic tests and synthetic fixtures for the active workflows.

Training and model lifecycle logic is shared across the five sport schemas.
The runtime registry is built from those schemas in `main.create_application`;
the filesystem data provider has sport-specific parsers for their formats.
The status service is process-local and is not a durable event store.

Requirements in this document describe current application behavior, not a
future implementation plan.

Identifiers in code (types, functions, parameters,
variables, fields, and persisted keys) MUST NOT collide with, shadow, or be
ambiguous with similarly named members of the selected backend or its
libraries, and MUST name what they actually hold. For example, a repository
method that persists a model MUST NOT be named like a backend method that
saves model weights, and a value scored on training data MUST NOT carry a name
that suggests evaluation data.

## 2. Selected Python technology

The active stack is:

| Concern | Selection | Required use |
|---|---|---|
| Runtime | Python 3.12 | Requires Python `>=3.12,<3.13`; `uv.lock` fixes resolved dependencies. |
| REST/API | FastAPI with Pydantic 2 | Request validation, OpenAPI generation, and in-process API tests. |
| ASGI server | Uvicorn | Production entry point; no development reload in production. |
| ML API | Keras 3 with the TensorFlow backend | Keras owns model layers, optimizer integration, `.keras` model serialization, and inference. |
| Numeric arrays | NumPy | Typed, finite arrays at the domain/backend boundary. |
| CSV | Python standard-library `csv` | Preserve quoted-field behavior and produce source-located parser errors. Do not rely on implicit pandas type inference. |
| Model storage | Filesystem with JSON manifests and `.model.keras` artifacts | Model reports and artifacts are persisted under `<resource-root>/Networks/<SPORT>/`; discovery scans complete pairs. |
| Run status | In-memory `StatusService` | Per-process snapshots; finished runs remain until dismissed or process exit. |
| Configuration | Pydantic Settings | Load `SPORTSNEURD_` environment variables and `.env` values into `AppSettings`. |
| Tests | pytest | Unit, integration, API, and end-to-end suites; no production credentials or network access. |
| Packaging/lint | `pyproject.toml`, a lockfile, Ruff, and a static type checker | Reproducible install, lint, formatting, and type-check commands documented in the repository. |

The active dependency versions are pinned in `python-app/pyproject.toml` and
`uv.lock`, including Keras 3 and TensorFlow. Model manifests record the Keras
and TensorFlow versions, backend identity, and application version. The
application uses no second ML framework.

The current runtime uses a bounded in-process batch executor and filesystem
caches; it does not use pandas, a task broker, a cache server, or a database.

## 3. Package layout and dependency rules

The active `src/` layout is:

```text
pyproject.toml
src/sportsneurd/
  __init__.py
  main.py                    # FastAPI construction and lifespan wiring
  api/
    common.py                # error response and shared API dependencies
    ncaabb.py                # NCAA route adapter
    mlb.py                   # MLB route adapter
    nfl.py                   # NFL route adapter
    cfb.py                   # college-football route adapter
    nba.py                   # NBA route adapter
    sports.py                # shared sport routes and DTOs
    admin.py                 # data and odds download routes
  application/
    training.py
    batch.py
    evaluation.py
    tournament.py
    predictions.py
    process_manager.py
    worker_lifecycle.py
  domain/
    datasets.py
    errors.py
    models.py
    metrics.py
    layouts.py
    preprocessing.py
    schemas.py
  sports/
    registry.py
    games.py
    csv_values.py
    ncaabb/
      module.py
      csv_repository.py
    mlb/
      module.py
      csv_repository.py
    nfl/
      module.py
      csv_repository.py
      playoff_results.py
    cfb/
      module.py
      csv_repository.py
    nba/
      module.py
      csv_repository.py
  adapters/
    balldontlie.py
    keras_backend.py
    filesystem_resources.py
    model_repository.py
  config.py
  main.py
  status.py
tests/
  unit/ repository/ keras/ api/ integration/ e2e/
```

The active dependency direction is:

```text
FastAPI routers -> application services -> domain contracts
                                      |-> filesystem/model adapters
                                      |-> Keras backend adapter
sport parsers and schemas ----------> domain records
```

Rules:

- `domain/` contains framework-independent records, schema, metrics,
  preprocessing, layout, and dataset logic.
- `application/` owns training, batch execution, evaluation, tournaments,
  downloads, scheduling, predictions, process management, and worker lifecycle.
- `sports/` defines each schema and its CSV/data parsers. Sport-specific data
  layout handling remains in the filesystem provider and parsers.
- `api/` validates requests, calls application services, and maps results to
  HTTP responses.
- `adapters/keras_backend.py` owns Keras/TensorFlow operations.
- `main.create_application()` wires the production registry and services;
  `create_app(settings, dependencies)` supports in-process tests.
- Importing modules does not start managed workers or scheduler tasks; runtime
  resources are started and stopped by the FastAPI lifespan.

## 4. Domain and sport-module contracts

### 4.1 Domain records and typed outcomes

The active domain records include:

- `SeasonData` (domain type): stable sport identifier, year,
  canonical team name, and a
  finite ordered feature vector;
- `TournamentParticipant`: year, canonicalizable team name, and an integer
  target label/victory count;
- `SportSchema`: stable ID/display name, versioned feature schema, ordered
  feature names/classes, declared season/training years, and optional smoothing
  multiplicities;
- network report JSON: network ID, sport, resolved dimensions/layout, year
  splits, preprocessing and training settings, metrics, and timestamps;
- `ModelSpec`: resolved architecture, output classes, activation/loss,
  optimizer/initializer, learning rate, L2 value, and seed;
- `TrainingOutcome`: training status, model ID/report, metrics, epoch count,
  stopping reason, resolved layout, and class order;
- JSON model manifest: filesystem repository metadata associated with a model;
- `ModelHandle`: a successfully loaded persisted model plus its descriptor,
  manifest, and fitted preprocessor;

Use immutable dataclasses (or equivalent immutable models) for records that
cross service boundaries. Convert NumPy values to ordinary finite Python
numbers before JSON serialization or storage.

### 4.2 Sport registry and extension contract

`SportRegistry` is built from an explicit iterable of `SportSchema` instances.
It rejects duplicate sport IDs, blank display names/feature names, duplicate
feature names, and missing/duplicate output classes. `SportSchema` derives
input/output widths from the ordered feature and class tuples.

The schema and dataset tests include a synthetic schema to exercise registry
and dataset assembly behavior. The production registry contains NCAABB, MLB,
NFL, CFB, and NBA.

Sport-specific feature lists, labels, aliases, input widths, output order,
CSV layouts, year declarations, smoothing multiplicities, and tournament
behavior are defined by the active schema and parser code. The active
production schemas include:

- NCAA uses `ncaabb-season-v1`, 64 ordered inputs, and classes `[0, 1, 2, 3,
  4, 5, 6]`; retain the intentional duplicate feature at index 21.
- MLB uses `mlb-season-v1`, 78 ordered inputs, and six declared outputs;
  validate actual label range/order against fixtures and data. Map the
  `errors` feature from CSV `E`, not `#Fld`.
- NFL uses `nfl-season-v2`, 48 ordered inputs (46 CSV-derived plus
  `homeWinLossRatio` and `awayWinLossRatio` from BDL games files), and output
  classes `[0, 1, 2, 3, 4, 5]`. The games reader is sport-neutral and lives in
  `sports/games.py`. NFL offense and defense files each have two headers
  and 28 fields per data row. Defense columns 17 and 20 are not model inputs.
  Participant files have one header and two fields per data row; join both
  season files and participants by canonical team name in the same year.
  Preserve the NFL year manifests, Washington aliases, and exact feature
  column mapping in the system/domain spec.
- CFB uses `cfb-season-v1`; NBA uses `nba-season-v2`. Both have six output
  classes and include their sport-specific year declarations and parsers.
- Schemas declare candidate season and training years. For NBA and NFL,
  filesystem availability is discovered from numeric season folders; the
  provider exposes a year only when required data and labels validate.
- Production datasets, aliases, participants, model
  artifacts, and runtime properties are external deployment inputs. Keep
  required resources explicit, use synthetic fixtures for parser and alias
  behavior, and never treat an absent production file as an empty resource.
- Apply canonical aliases consistently before joins. A team may have multiple
  aliases and aliases may be shared across rows; treat all linked names as one
  team resolved deterministically to a single canonical name, independent of
  row order. NCAA training and evaluation exclude unmatched teams and
  participants only in the affected year and report possible missing aliases
  or rows. NCAA season statistics are selected by each year's tournament
  participants before parsing features or checking joins; nonparticipants do
  not affect training or evaluation. Tournament inference rejects incomplete
  joins. Duplicate year/team rows and distinct season records resolving to one
  team remain errors.
- Use standard-library CSV parsing with `newline=""`, explicit encoding,
  explicit header-row handling, and exact field-count validation. Every parse
  error MUST identify file/resource key, year where applicable, row, column,
  expected value/shape, and actual value/shape.
- Skip CSV header rows without validating their names or contents. Data columns
  retain their documented positional order.
- Fill blank or whitespace-only numeric season statistics with zero across the
  supported sports, including training, evaluation, and inference data. Reject
  malformed or non-finite nonblank statistics, missing team names,
  missing participant labels, and out-of-range values. Missing team rows
  follow the sport and operation-specific join policy above.
- Provider-defined aggregate rows MUST be excluded from team records, joins,
  training, and inference; validate participant joins against actual teams.
- Do not assume production data is checked in. Synthetic fixtures are
  required; production roots are explicit configuration.

### 4.3 Dataset construction

Build examples by iterating participant rows in deterministic
year/team order, resolving each participant to a complete season record for
the same year, and pairing the exact ordered features with its integer class.
Split by explicitly requested disjoint years; do not randomly split records
across years. Current dataset construction does not map features across years.

Only training examples may be shuffled, using a seed derived from and recorded
with the request. Evaluation and inference ordering MUST remain stable.
Training smoothing defaults to disabled. Evaluation smoothing defaults to
enabled through `AppSettings`; request fields override their corresponding
settings independently. Smoothing uses each schema's configured per-class
multiplicities and records both choices in the manifest. MLB has no configured
multiplicities, so smoothing leaves its dataset unchanged.
The optional `smoothTrainingData` and `smoothEvaluationData` request booleans
override `SPORTSNEURD_SMOOTH_TRAINING_DATA` and
`SPORTSNEURD_SMOOTH_EVALUATION_DATA`, respectively. Defaults are false for
training and true for evaluation.
Do not replace smoothing with implicit
class weighting or another resampling strategy.

Validate array contracts at every boundary:

- features have shape `(n, feature_count)` and finite numeric values;
- labels have shape `(n,)`, integer dtype/values, and belong to the module's
  output class order;
- `n` is nonzero for operations requiring training/evaluation;
- reject ragged arrays, NaN, infinity, unknown class values, and dimension
  mismatches with typed domain errors.

## 5. Keras backend and model lifecycle

### 5.1 Keras adapter contract

Define a framework-neutral backend protocol with operations equivalent to:

- `build(resolved_spec) -> backend model handle`;
- `train_one_epoch(handle, x_train, y_train, seed/context) -> training info`;
- `predict_scores(handle, x) -> float array`;
- `save(handle, path)` and `load(path, expected_spec)`;
- backend identity/version and input/output shape inspection.

The fake backend used by unit tests implements the same protocol. The
application service owns epoch scheduling, stopping and threshold rules,
metric computation, run status, and persistence decisions. Keras callbacks or
Keras metric defaults do not define the application's contract.

### 5.2 Model construction and training

Implement a Keras Functional or Sequential model using an input tensor of the
module's exact feature width, the resolved ordered hidden dense layers, and a
final dense layer whose units equal the module's class count. Generic code
MUST derive both widths and output class order from the active sport/task
contract.

The standard categorical-classification profile MUST use:

- integer labels in the module's declared class order;
- a softmax output;
- sparse categorical cross-entropy, unless an explicitly validated,
  supported compatibility option requires a different loss;
- an explicitly configured Keras optimizer and initializer;
- L2 regularization only when resolved configuration requests it.

Validate activation/loss/output combinations before constructing a model.
Reject unsupported enum values rather than silently mapping them to a
default. Provide an explicit, unit-tested compatibility mapping for every
option the API claims to accept.

Training MUST be controlled one epoch at a time by the application service.
Each epoch call MUST use the complete training set exactly once, with Keras
internal shuffling disabled; deterministic shuffling, if enabled, is prepared
by the application using the recorded seed.

Training and evaluation are two distinct phases:

1. **Training phase.** At each configured `networkEvaluationIndex` interval (and
   at the final epoch), the service scores the network on the **training data
   only** and computes the training error as `1 - macro recall` on that data.
   If the training error is strictly below `maxNetworkError`, training stops
   early. The evaluation dataset is assembled and transformed before the epoch
   loop, but evaluation rows are not used for model updates or scored during
   this phase.
2. **Evaluation phase.** If and only if the training phase stopped because
   `maxNetworkError` was reached, the service scores the network exactly once on
   the evaluation data, computes the canonical metrics, and applies the
   evaluation accuracy threshold to decide whether to persist.

If `maxNumberOfTrainingEpochs` is exhausted without reaching `maxNetworkError`,
the evaluation phase MUST NOT run; the model is discarded as
completed-below-target and no evaluation metrics exist. Do not fit on
evaluation rows or fit preprocessing again for evaluation or inference.

Progress reporting is independent of stopping. An optional `reportingInterval`
request property (positive integer, in epochs) controls progress-detail
frequency at DEBUG; the default training log level is INFO. At DEBUG, progress
is eligible every 10% of
`maxNumberOfTrainingEpochs`, or every epoch when fewer than ten. Progress lines
report only training-data values (Keras training loss, training error, and
training accuracy). When the evaluation phase runs, the single-run completion
summary also reports its metrics and threshold decision. Reporting does not
change when training stops.
When the maximum epoch count is reached without training error falling strictly
below `maxNetworkError`, log the final training error, target, and readable
training confusion matrix at INFO. Evaluation is not run in this case. Progress
detail lines are DEBUG; the single-run completion summary is INFO.
Every completed batch iteration logs evaluation metrics and its confusion
matrix at INFO if evaluation ran; otherwise it logs training metrics and the
training confusion matrix.
The outcome explains whether the training error target and evaluation
performance threshold were met and whether the network was saved.
The final batch summary reports requested, started, and not-started iterations;
trained and saved networks; networks that did not meet the training target;
trained networks below the evaluation accuracy threshold; failures,
cancellations, training and evaluation years, total attempted-iteration time,
and average time per started iteration (including unsuccessful attempts, or
unavailable if none started). Trained includes both saved
and evaluation-rejected networks. These counts are included in the final batch log summary.
The summary also reports the structure algorithm, distinct hidden-layer counts
from completed layouts, updater, hidden and output activation functions,
L2 regularization lambda, and learning rate. If no iteration completed, the
hidden-layer count is unavailable.

**Locked terminology.** These terms MUST NOT be conflated in code, logs, JSON,
or docs. "Held-out" is not used; the data not trained on is the *evaluation
data*.

| Term | Definition | Data | Used for |
| --- | --- | --- | --- |
| `training_loss` | Keras per-epoch cross-entropy loss, the quantity backpropagation minimizes. Not a rate; not comparable to `maxNetworkError`. | training | Diagnostics only |
| `training_error` | `1 - macro recall` of the network's predictions on the training data. 0 means every outcome category is right on the training games. | training | Early stop: stop when strictly `< maxNetworkError` |
| `training_accuracy` | Fraction of training rows predicted correctly. | training | Diagnostics |
| `eval_error`, `eval_accuracy`, `eval_precision`, `eval_recall`, `eval_f1` | Canonical metrics on the evaluation data; `eval_error = 1 - eval_recall`. | evaluation | Persist when `eval_accuracy * 100 >= networkPerformanceThreshold` |
| `eval_composite_percent` | Mean of eval accuracy, precision, recall, F1, times 100. | evaluation | Diagnostic |

Rate-style values are fractions in 0-1; `training_loss` and percentage fields
are not. A very low `training_error` with a high
`eval_error` indicates overfitting, not a defect; the remedy is tuning
(regularization, layer sizes, epochs, `maxNetworkError`), not a code change. A
`training_error` can jump directly from above to far below `maxNetworkError`
(including to 0) between checks, particularly with `networkEvaluationIndex` of
1, so the stop point can undershoot the target.

Progress detail is emitted at DEBUG; the default training log level is INFO.
Console output MUST use these exact field names. Progress
lines (`Training progress ...`) carry `sport`, `model_id`, `correlation_id`,
`epoch=<n>/<max>`, `training_loss`, `training_error`, `training_accuracy`,
`max_network_error`, and `decision` (`continue`, `monitoring_only`,
`early_stop`, or `maximum_epochs_reached`). The single `Network evaluation ...`
line carries the `eval_*` fields, `performance_threshold`, and
`qualifies_for_persistence`. Only milestone epochs, the stopping epoch, and the
final epoch print; `networkEvaluationIndex` schedules checks, never printing.

Cancellation is checked at epoch boundaries, before evaluation/persistence,
and between batch iterations. Batch, simulation, and download runs can be
cancelled through the status API. Model/array references are released after
each batch iteration.

Seed Python's `random`, NumPy, and TensorFlow/Keras before model construction.
Enable TensorFlow deterministic operations where supported and configured.
Record the seed and resolved deterministic settings. Bitwise equality across
hardware/runtime versions is not promised; tests MUST use documented numeric
tolerances and must never equate a seed with guaranteed cross-version
identical weights.

### 5.3 Preprocessing and metrics

Implement versioned preprocessing in the domain layer, not by fitting an
untracked Keras or scikit-learn transform. Fit only on training features.
Persist the training-fitted state, including constant-column markers, and
reuse it unchanged for evaluation, tournament, and single-record inference.
Implement the three formulas, zero-denominator behavior, out-of-range
handling, and missing/non-finite rejection exactly as defined in the
system/domain specification.

Implement metrics in pure Python/NumPy, not Keras defaults:

- prediction class is argmax; a tie selects the lowest class index;
- confusion matrix rows are actual classes and columns are predicted classes;
- calculate accuracy and unweighted macro precision, recall, and F1 over the
  module's complete ordered class list;
- zero denominators yield zero for the affected metric;
- `realNetworkAccuracy` is the arithmetic mean of accuracy, precision,
  recall, and F1;
- the early-stop condition is `1 - recall < maxNetworkError`, where recall is
  the macro recall of the network scored on the **training data**. It is kept separate from the accuracy save threshold,
  which is computed from the **evaluation data**.

The threshold is a percent in `[0,100]`; persist when and only when early-stop
criteria have been reached and the evaluation-data `networkAccuracy * 100 >=
threshold`.
Use strict `<` for the early-stop comparison as specified. Record actual
stopping epoch, the training error at that epoch, the evaluation values, stop
reason, and threshold decision.

### 5.4 Configuration mapping for Keras

`AppSettings` loads runtime settings from `SPORTSNEURD_` environment variables
and `.env`. Request DTOs and application services validate model options;
resolved model-affecting request values are recorded in saved manifests.
Current settings and defaults are listed in `python-app/README.md`.

Keras mappings MUST be explicit and tested. Unsupported/semantically
incompatible choices such as a loss/activation pair invalid for the selected
classification schema MUST fail validation before allocating a model. Store
the canonical resolved Keras identifiers and relevant numeric values rather
than only strings.

## 6. Training, persistence, and batch behavior

### 6.1 Single training

The training service MUST execute this sequence:

1. Validate sport, descriptor fields, supported/disjoint years, labels,
   options, request limits, and resolved architecture.
2. Allocate a model UUID and correlation ID; register process-local run status.
3. Resolve the sport schema and effective request/settings values.
4. Build training and evaluation arrays; fit preprocessing only on training
   features, then transform both arrays with that fitted state.
5. Build and train a new Keras model, checking cancellation at each epoch.
6. At configured intervals, score the network on the training data only and
   apply the early-stop rule. Stop when `maxNetworkError` is reached or
   `maxNumberOfTrainingEpochs` is exhausted. Evaluation rows are not used for
   model updates or scored during this step.
7. Only if training stopped by reaching `maxNetworkError`, score the network
   once on the evaluation data with the domain metrics.
8. Persist atomically only if early stopping and evaluation accuracy threshold
   both qualify. Otherwise return HTTP `200` with an unsaved training report
   and discard model state.
9. End process-local run status and release transient state on success,
   below-threshold completion, and failure.

Failures MUST be distinct from valid below-threshold completion. Repository
or backend failures MUST NOT be converted to an empty success. Model state
that is not persisted MUST be released when the training request completes.
Persisted models may be loaded for an operation and released afterward; an
optional bounded cache of loaded persisted models is out of scope for v1.

### 6.2 Keras artifact and atomic repository

Store each persisted model and its JSON report/manifest under its
uppercase sport directory, without UUID subdirectories:

```text
<resource-root>/Networks/
  <SPORT>/
    <model-uuid>.model.keras
    <model-uuid>.json
```

The JSON file is the source of truth and the backend-neutral manifest. Networks
are discovered by scanning `<resource-root>/Networks/<SPORT>/*.json` with the
matching `.model.keras` artifact. No database stores model or run information.
It MUST preserve the complete network report (`networkReport`) and include the full contract in
the interfaces/storage spec: artifact/schema versions, UUID and sport,
ordered feature names/hash, output classes, exact architecture, backend and
runtime versions, preprocessing type/state, years, seed, resolved optimizer
and other hyperparameters, metrics, stop reason, threshold decision,
timestamps, and app version. JSON serialization MUST reject NaN/infinity and
be stable enough for deterministic tests.

Saving MUST be reader-atomic:

1. create a uniquely named temporary directory on the same filesystem;
2. save the Keras artifact and JSON manifest there;
3. flush/fsync files and directory where supported;
4. reload the temporary artifact through the Keras adapter and validate
   identity, shapes, preprocessor, and finite predictions;
5. publish the model without overwriting an existing file, then publish the
   JSON without overwriting; the JSON is the completion marker;
6. the JSON manifest is the completion marker.

Publication MUST NOT overwrite an existing model ID, including a same-ID
collision in another sport directory. On failure, remove only the operation's
specific temporary artifacts; never delete another model or prior valid
artifact. An incomplete pair (model without JSON, or JSON without model) MUST
remain undiscoverable and be skipped by listing.

Loading MUST verify UUID, sport, schema hash/version, output classes,
dimensions, Keras/backend compatibility, fitted preprocessor, and finite
predictions before returning a model handle. Reject corrupt, truncated,
unknown-version, mismatched, or unsupported artifacts with typed errors.
Listing MUST read only JSON manifests and MUST NOT load model weights. Unreadable
or mismatched manifests are skipped individually.

### 6.3 Bounded batch jobs

Batch requests MUST be accepted with a positive bounded iteration count,
assigned a correlation/job ID before queue insertion, and return `202`.
Progress and terminal state are discoverable from `GET /status` (§8.4). A
cancelled batch run reports the `CANCELLED` outcome in `/status`.
Use a bounded in-process queue and a fixed number of worker slots configured
at startup; reject overload explicitly instead of creating unbounded tasks or
threads. The v1 deployment MUST run one Uvicorn worker process so queue and
training-concurrency limits are application-wide; multiple worker processes
or replicas require a separately specified shared job coordinator. Default to
one active TensorFlow training job unless deployment
configuration and measured tests justify a higher safe limit.

Each accepted batch uses its request settings for its iterations. Each
iteration gets a fresh model ID and a resolved seed and independently reports
persisted, below-threshold, cancelled, or failed outcomes through logs and
batch summary counts. Continue after a failed
iteration only according to an explicit batch policy. Check cancellation
before every iteration and at every epoch. Shutdown stops acceptance of new
batches, then drains or cancels active work before its configured deadline;
no partial model bundle may be exposed.

When the request omits a seed, choose a random integer from 0 through 1,099,511,627,776
inclusive for each single run or batch iteration. Repeats are permitted.
An explicit seed is used directly for a single run and incremented by the
1-based iteration number for batch runs. Record the resolved seed.
For seeds beyond NumPy's 32-bit seed range, derive a compatible backend
seed from the full run seed while retaining the full seed for layout, shuffling,
and Keras initializer randomness.

Do not rely on FastAPI's unbounded/default request thread behavior as a job
queue. CPU-bound synchronous Keras operations MUST run outside the event loop.
The application factory owns and closes the executor/worker resources through
FastAPI lifespan. No worker may be launched as an import-time side effect.

## 7. Data, status, and configuration

### 7.1 Resource repository

Read all assets through an injected in-process resource repository. Validate
sport/year/file identifiers, resolve paths beneath configured read roots, and
reject absolute paths, `..`, symlink escapes, unsupported extensions, and
invalid identifiers. Missing data MUST produce explicit errors, never a
fabricated `"NO DATA"` sentinel or empty matrix. A missing file error MUST
include the full resolved path that was searched.

`SPORTSNEURD_RESOURCE_ROOT` contains sport directories under
`<root>/<SPORT>/data/<YEAR>/`; the NCAA alias file is
`<root>/NCAABB/data/SeasonData-Alias.csv`. The active sport names are NCAABB,
MLB, NFL, CFB, and NBA. Production data are external deployment inputs.

The filesystem provider caches parsed training/tournament seasons in
thread-protected dictionaries keyed by sport and year, checking source file
signatures before reuse. These caches do not have a configured capacity or
TTL. Batch training additionally reuses assembled datasets for the duration of
that batch; tournament inference builds one feature matrix per simulation.

### 7.2 Process-local status

`StatusService` keeps run snapshots in memory for the lifetime of one process.
Snapshots are keyed by correlation ID and include run type, sport, timestamps,
activity, progress, outcome, result, request body, and data locations where
available. Finished runs can be dismissed through `DELETE
/status/runs/{correlationId}`. Batch training, tournament simulation, and data
download runs expose cancellation through `POST
/status/runs/{correlationId}/cancel`. This status API is not durable and does
not provide management-event search or persistence.

### 7.3 Configuration and observability

`AppSettings` validates typed environment-backed values. Application startup
creates and checks the writable model directory. `GET /health/live` returns
`{"status":"UP"}`; `GET /health/ready` verifies that model storage is writable
and otherwise returns `503`. Logs use Python logging with configurable
training and access levels. Request errors are translated by the shared API
error handlers; credentials are not included in logs.

## 8. HTTP and wire contracts

### 8.1 FastAPI construction

Build the application through `create_app(settings, dependencies)` and a
FastAPI lifespan context. Routers receive application services through
dependency injection. Do not use global mutable service singletons, except the process status service
described in §8.4.

Register NCAABB, MLB, NFL, CFB, and NBA routers, optional download/odds
routers, and health/status routes.
Sport-specific route handlers MUST only perform transport validation,
invocation, and response mapping. Configure request-body limits and content
types. Generate OpenAPI from explicit Pydantic request/response DTOs; do not
serialize domain dataclasses or NumPy arrays implicitly.

### 8.2 Active routes

The same route family is mounted for `ncaabb`, `mlb`, `nfl`, `cfb`, and `nba`:

| Method and path | Current behavior |
|---|---|
| `GET /{sport}/networks` | Lists complete, readable persisted reports without loading model weights. |
| `GET /{sport}/networks/summary` | Counts persisted networks overall, by individual year, and by exact training/evaluation year sets. |
| `GET /{sport}/networks/metadata` | Returns metadata derived from batch-training and simulation DTOs. |
| `GET /{sport}/networks/{networkId}` | Returns a persisted report or JSON `null` for an unknown ID; validates UUID. |
| `POST /{sport}/networks` | Trains synchronously; returns a persisted report or an unsaved report with `networkSaved: false`. |
| `POST /{sport}/networks/batch` | Accepts bounded background batch training and returns `202` with `batchTrainingRunId`. |
| `GET /{sport}/trainingYears` | Returns usable provider years when available, otherwise the schema's training years. |
| `GET /{sport}/tournamentYears` | Returns years for which tournament data are usable. |
| `GET /{sport}/predictions/schedule` | Returns recent/upcoming game schedules; `lookbackDays` defaults to 7. |
| `POST /{sport}/simulations` | Takes `tournamentYear`, uses persisted networks for that sport, returns text/CSV, and sets `X-Networks-Used`. |

NCAABB additionally exposes
`GET /ncaabb/evaluate/networks/{networkId}/{evaluationYear}`. The
`/admin/downloads`, `/admin/downloads/{jobId}`, and `/admin/odds/downloads`
routes are mounted when their services are configured. Validation failures
return `400` with `code`, `message`, `details`, and `correlationId`; domain
not-found and conflict errors map to `404` and `409`, and unexpected or
repository failures return `500`.

`/health/live` and `/health/ready` are always registered. `/status` returns
process-local run snapshots. Managed managers/workers additionally expose
`/status/metrics`; workers expose `/status/logs`. Managers expose worker
acquisition, release, and renewal routes. Worker-control routes under
`/_worker/` require the manager's internal token.

### 8.3 Tournament inference

`POST /{sport}/simulations` accepts `tournamentYear`. The router obtains all
persisted report IDs for the sport and passes them to the tournament service.
The service validates the year, loads and validates the complete tournament
season before model inference, deduplicates network IDs, and filters using
manifest metadata before loading model artifacts. A model is excluded when its
sport or year metadata is invalid, its training years overlap evaluation years,
or the tournament year is in its training/evaluation years (evaluation-year
use is disabled by default).

For each eligible model, the service applies the saved preprocessor and checks
that predictions have the expected finite probability shape. For each team,
its distance score is the sum of `probability * (class index +
tournamentDistanceFactor)` over output classes. The service sums distances
across used models, sorts by descending score then ascending team name, and
returns CSV with `Rank,Team Name,Tournament Score,Average Tournament Score`.
The response header `X-Networks-Used` reports the number of models that
contributed. If no persisted model can be used, the request fails rather than
returning a successful empty ranking.

NFL inference additionally attempts a retrospective playoff comparison when
`<resource-root>/NFL/data/<year>/playoff_results.csv` is available and valid.
It reports ranking accuracy by round and overall, playoff-team coverage among
the top N, champion/runner-up ranks, and a fixed-slot predicted bracket
reconstructed from actual results. The bracket is an approximation based on
hindsight, not NFL reseeding. An unavailable or invalid results file is logged;
it does not change the ranking response.

### 8.4 Process status, port binding, and CORS

`StatusService` is thread-safe and keeps process-local run snapshots keyed by
`correlationId`. `/status` serializes camelCase fields with epoch-millisecond
timestamps, including `port`, `startedAtMillis`, and a `runs` list. Run
snapshots can carry request bodies and data locations where the application
service supplies them. Finished runs can be dismissed. When running as a
managed manager or worker, `/status` also includes `role`, `managerId`, and
`pid`.

`/status/metrics` exists only for managers and managed workers. It reports
process CPU seconds, monotonic sample time, logical CPU count, resident and
physical memory, thread count, uptime, and available per-process disk read and
write byte counters. `/status/logs` exists only for
workers and returns up to 1 MiB of UTF-8-safe output per byte offset.
Managers acquire workers; workers require the current lease on run-starting
POST requests. Managed-worker idle shutdown, lease expiry/renewal, request
activity, and manager draining are implemented by `WorkerLifecycle` and
`ProcessManager`.

`main.run()` binds the first free port in the configured range and passes the
bound socket to Uvicorn. `create_app` registers CORS using configured origins,
allows `GET`, `POST`, `DELETE`, and `OPTIONS`, and permits the
`Content-Type` and `X-Worker-Lease` request headers. Metadata fields are derived
from batch-training and simulation DTO aliases.

## 9. Verification

The pytest suite is organized by markers declared in `pyproject.toml`: `unit`,
`repository`, `keras`, `api`, `e2e`, and `integration`. Tests use temporary
resource/model roots, synthetic data, and controlled backends where practical.
The active suites cover schema and CSV parsing, dataset assembly, layouts,
preprocessing and metrics, training and batch behavior, model persistence,
tournament inference, HTTP routes, managed workers, downloads, and predictions
schedules. Keras tests exercise the real backend and model persistence.

Run from `python-app/`:

```sh
uv run pytest -m unit
uv run pytest -m "repository or api"
uv run pytest -m keras
uv run pytest -m e2e
uv run pytest -m integration
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

## 10. Memory and macOS Mach port management

Controlling process memory and macOS Mach port consumption is critical for
long-running training, evaluation, and tournament workloads. Minimize
unnecessary model, data, and framework allocations while preserving correct
results and concurrent service behavior.

- Use `train_on_batch` for each training epoch and invoke the model directly
  with `training=False` for predictions, rather than repeatedly calling Keras
  `fit` or `predict`. Prediction matrices are processed in chunks of at most
  32,000 rows.
- Compile batch-training models with `run_eagerly=True`. Train and evaluation
  feature matrices are prepared outside the epoch loop and reused; evaluation
  is scored once after the training stop condition is reached.
- Load persisted models for inference with `compile=False`, avoiding
  unnecessary optimizer reconstruction and state. Standalone evaluation uses
  the same inference backend and releases its model when the request ends;
  it does not explicitly call `gc.collect()`.
- After each batch-training iteration, release the outcome reference and call
  `gc.collect()` in a `finally` block, including cancellation and failure.
- For each tournament request, cache parsed season data by sport and year,
  invalidate it when its source files change, and build the feature matrix
  once for reuse across all models. After each model scoring attempt, call
  `gc.collect()` in a `finally` block, including skipped and failed attempts.
  Successful scoring must release its local model references before collection.
- Garbage collection is process-wide and may affect concurrent workloads.
  It reclaims unreachable Python cycles but does not guarantee that TensorFlow
  or the operating system returns native allocations or lowers RSS.

The Keras simulation-memory regression test warms up and repeatedly runs
simulations in a subprocess, then checks RSS and Mach-port growth. On macOS,
its probe uses `mach_port_names`; resource buffers are released by the process
when it exits. This is a regression check for that workload, not a general
bound on peak memory or TensorFlow's native allocations.

# Sportsneurd Python

A FastAPI service that trains neural networks (Keras) on team season statistics
and uses them to predict how far each team will go in a tournament. It supports
NCAA basketball (`ncaabb`), MLB (`mlb`), NFL (`nfl`), college football
(`cfb`), and the NBA (`nba`).

Run all commands from `python-app/`. Python 3.12 and `uv` are required.

## Contents

- [Install and run](#install-and-run)
- [Configuration](#configuration)
- [Managed workers](#managed-workers)
- [Status and predictions](#status-and-predictions)
- [Concepts](#concepts)
  - [How a network is trained](#how-a-network-is-trained)
  - [Batch training](#batch-training)
  - [Tournament simulations](#tournament-simulations)
- [Data handling notes](#data-handling-notes)
- [Server logging](#server-logging)
- [Checks](#checks)
- [Live training requests](#live-training-requests)

## Install and run

```sh
uv sync --frozen --extra dev
uv run sportsneurd
```

The server binds to the first free port in the range `SPORTSNEURD_PORT_START` to
`SPORTSNEURD_PORT_END` (default `8287`–`8400`) on `127.0.0.1`. The chosen port is
logged at startup. To use a different range, for example:

```sh
SPORTSNEURD_PORT_START=9000 SPORTSNEURD_PORT_END=9010 uv run sportsneurd
```

## Configuration

Runtime paths and limits are set with `SPORTSNEURD_` environment variables (or a
`.env` file).

Settings precedence (applies to every value, including both API keys): an environment variable, when set and non-empty, wins. Otherwise the value saved in the settings database is used. There are no built-in code defaults. On every start the backend inserts any missing setting into the settings database with its default value; existing database values are never overwritten. A setting that is missing from both the environment and the database stops startup with an error that names it. The ADMIN screen in the UI reads and saves these values through `GET /admin/settings` and `PUT /admin/settings/{key}`. Odds downloads require `SPORTSNEURD_THEODDSAPI_KEY`, and data downloads require `BALLDONTLIE_API_TOKEN`; startup stops if either is missing from both the environment and the database.

| Variable | Purpose |
| --- | --- |
| `SPORTSNEURD_BIND_HOST` | Bind address (default `127.0.0.1`). Managed workers require POSIX socket inheritance. |
| `SPORTSNEURD_PORT_START`, `SPORTSNEURD_PORT_END` | Inclusive port range the server scans for a free port (defaults `8287` and `8400`; `PORT_END` must be ≥ `PORT_START`). |
| `SPORTSNEURD_CORS_ALLOWED_ORIGINS` | CORS origins (default `["http://localhost:3000"]`). |
| `SPORTSNEURD_RESOURCE_ROOT` | Root of the season/participant CSV resources and the saved `Networks` directory. |
| `SPORTSNEURD_PERFORMANCE_THRESHOLD` | Persistence-threshold fallback as a percentage (default `70`); the request DTO defaults an omitted `networkPerformanceThreshold` to `51`, and this setting is used when that field is explicitly `null`. |
| `SPORTSNEURD_MAX_REQUEST_BODY_BYTES` | Maximum request-body size (default `1048576` bytes). |
| `SPORTSNEURD_SHUTDOWN_DEADLINE_SECONDS` | Batch shutdown wait deadline (default `30` seconds). |
| `SPORTSNEURD_BATCH_WORKERS`, `SPORTSNEURD_BATCH_QUEUE_CAPACITY` | Concurrent batch workers (default `1`) and waiting queue capacity (default `10`). |
| `SPORTSNEURD_SIMULATION_WORKERS` | Concurrent simulation workers (default `4`). |
| `SPORTSNEURD_TOURNAMENT_DISTANCE_FACTOR` | Tournament scoring factor (default `0`). |
| `SPORTSNEURD_SETTINGS_DB` | Optional path to the settings SQLite file. Default `~/Library/Application Support/SportsNeurd/settings.db`. |
| `BALLDONTLIE_API_TOKEN` | API token for the balldontlie season-download endpoint. Required only to start a download job; never logged. |
| `BALLDONTLIE_REQUEST_INTERVAL_SECONDS` | Optional. Seconds between balldontlie requests for NBA and NFL (default `15`, which fits the 5 requests per minute tier). Raise the value only if your data tier allows fewer requests per minute; lower the value only if your tier allows more. Must be greater than 0. |
| `BALLDONTLIE_NCAABB_REQUEST_INTERVAL_SECONDS` | Optional. Seconds between balldontlie requests for NCAABB (default `1.05`, which keeps requests under 60 per minute). Must be greater than 0. |
| `SPORTSNEURD_THEODDSAPI_KEY` | API key for The Odds API. Required only for `POST /admin/odds/downloads`; never logged. When set, scheduled odds downloads run for `SPORTSNEURD_ODDS_SCHEDULE_SPORTS` (default `["NBA","NFL","NCAABB"]`) at 06:00 and 14:00 in America/Chicago. |
| `BALLDONTLIE_API_TOKEN` (scheduled run) | When set, the backend re-downloads the latest season folder (highest year under `<SPORT>/data`) for each sport in `SPORTSNEURD_DOWNLOAD_SCHEDULE_SPORTS` (default `["NBA","NFL","NCAABB"]`) at its own time daily in America/Chicago: NFL at 06:30, NBA at 07:00, NCAABB at 07:30. A sport with no season folder is skipped. A job that ends in any state is not repeated that day. A job waits and retries every 15 minutes while another download job is active. |
| `SPORTSNEURD_ODDS_SCHEDULE_SPORTS`, `SPORTSNEURD_DOWNLOAD_SCHEDULE_SPORTS` | Sports for the scheduled runs (JSON lists). Odds default is `["NBA","NFL","NCAABB"]`; download default is `["NBA","NFL","NCAABB"]`. Schedules run only while a non-worker backend process is running; missed schedule slots are skipped on startup. Only one process holds `resources/.daily_scheduler.lock` (`fcntl`, so macOS and Linux only). |
| Scheduled prediction snapshot | The prediction snapshot job runs daily at 12:00 in America/Chicago. It runs `npm run snapshot:predictions` in `ui-app`, which needs the UI running on `SNAPSHOT_UI_URL` (default `http://localhost:3000`). A failed run is logged and not repeated that day. |
| `SPORTSNEURD_MAX_BATCH_ITERATIONS` | Maximum iterations per batch request (default 10,000). |
| `SPORTSNEURD_SMOOTH_TRAINING_DATA`, `SPORTSNEURD_SMOOTH_EVALUATION_DATA` | Enable smoothing independently (defaults `false` and `true`, respectively); request fields `smoothTrainingData` and `smoothEvaluationData` override these defaults. Sports without configured smoothing multiplicities are unchanged. |
| `SPORTSNEURD_TRAINING_LOG_LEVEL` | `INFO` (default) or `DEBUG`; single-network runs always log a detailed summary at `INFO` (including early-stopped runs), and `DEBUG` adds progress at the training reporting intervals. |
| `SPORTSNEURD_ACCESS_LOG_LEVEL` | `INFO` (default) suppresses routine HTTP access logs; `DEBUG` shows them. Endpoint warnings and errors are always enabled. |
| `SPORTSNEURD_PROCESS_MANAGER` | Enable the opt-in worker manager (`false` by default). |
| `SPORTSNEURD_WORKER_IDLE_MINUTES` | Minutes before an idle managed worker exits (default `5`; positive finite number). |
| `SPORTSNEURD_WORKER_LEASE_SECONDS` | Inactive reservation timeout in seconds (default `900`; positive finite number). |

**Saved networks.** Each saved network is two files under
`Networks/<SPORT>` in the resource root (for example `Networks/NCAABB`,
`Networks/MLB`, or `Networks/NFL`):

- `<UUID>.model.keras`: the trained Keras model.
- `<UUID>.json`: its network report and manifest (settings, metrics, and the
  training and evaluation years).

Networks are discovered by scanning these JSON files. The application does not
persist run/event status; status is held in memory by each process.

## Managed workers

Start one persistent manager with `SPORTSNEURD_PROCESS_MANAGER=true uv run
sportsneurd`. The normal server remains unchanged when this setting is absent.
The manager runs the configured daily scheduler; managed workers never run it.
An OS lock at `<resource-root>/.manager.lock` prevents another manager for the
same resource root. Existing manually launched servers retain their behavior.
Managed workers require POSIX (macOS/Linux), a writable resource root, and free
ports in the configured range. The manager holds each listening socket while
starting its worker, and acquisition returns an error if startup fails. When a
worker cannot be contacted, acquisition waits up to three seconds for a
confirmed process exit before reaping it and trying another worker; otherwise
it returns 503 without killing or discarding the live worker. Retry if a
worker's shutdown takes longer.

The manager's `/status` contains `"role":"manager"`; workers report
`"role":"worker"`. Both include their process ID as `pid`. Clients use:

1. `POST /manager/workers/acquire` →
   `{"port":8288,"leaseId":"...","leaseSeconds":900}`.
   The manager atomically reserves an idle worker or starts another.
2. Send preparation and run requests to that worker. Every run-starting POST
   must include the `X-Worker-Lease: <leaseId>` header; a missing, expired, or
   incorrect lease returns 409. This applies to `/{sport}/networks`,
   `/{sport}/networks/batch`, `/{sport}/simulations`, `/admin/downloads`, and
   `/admin/odds/downloads`. Request bodies are unchanged. Metadata, status,
   log reads, and cancellation do not require the header.
   For preparation that may exceed `leaseSeconds`, call
   `POST /manager/workers/{port}/renew` with `{"leaseId":"..."}` well before
   expiry and periodically thereafter (for example, every 60 seconds with the
   default timeout).
3. `POST /manager/workers/{port}/release` with `{"leaseId":"..."}` when
   the reservation is no longer needed. Invalid, expired, or already released
   leases return 409. Never share a lease between independent clients.

Abandoned reservations expire after the configured timeout. An in-flight worker
HTTP request, queued batch, or active run prevents expiry, and the timeout is
renewed after work ends. Status and log polling do not renew leases or reset the
idle timer. There is an unavoidable tradeoff: a disconnected client and a client
doing entirely local preparation are indistinguishable. Therefore local
preparation lasting longer than the timeout **must** renew the lease. A client
that loses a lease should stop preparation and reacquire; a stale client cannot
start a new run. Leases are not general authentication for worker read or
cancellation endpoints.

`GET /status/logs?offset=0` on a worker returns `{"text":"...","offset":N}`.
Pass the returned byte offset to retrieve the next UTF-8-safe chunk (up to 1 MiB
of bytes); poll repeatedly until no new text is returned. Invalid UTF-8 is
replaced. The worker's startup, stdout, stderr, and inherited child output share
an unbounded temporary file, so storage usage grows with output. Logs are
available only while the worker is alive, not after exit. Do not bind these
unauthenticated status, metrics, or log endpoints to an untrusted network.

`GET /status/metrics` on a manager or worker returns the process CPU time,
monotonic sample time, logical CPU count, resident memory, host physical memory, thread count,
uptime, and disk read/write byte counters when available. It measures the server
process, not its child processes. Reading metrics
does not extend a worker's idle timeout.

Idle shutdown starts after the last request, run, or reservation ends; polling
does not extend it. `POST /status/shutdown` can also stop an idle managed worker;
it returns 409 if the worker has a lease, request, queued job, or active run.
Gracefully stopping the manager drains workers: new work is
rejected while existing requests and runs finish, then each worker exits. If a
worker cannot be contacted during shutdown, it retains its independent idle and
lease timeouts. A crashed manager cannot reattach to old workers; they eventually
exit on their own. Keep the manager running to continue scheduled jobs.

## Status and predictions

`GET /status` reports the process port, start time, and in-memory run snapshots.
Each run includes its type, sport, correlation ID, start/end times, activity,
progress, outcome, result, request body, and data locations when available.
Finished runs remain listed until dismissed with
`DELETE /status/runs/{correlationId}`. Cancel supported active runs with
`POST /status/runs/{correlationId}/cancel`; batch training, simulations, and
downloads are cancellable. `POST /status/shutdown` returns `202` when shutdown
can begin and `409` while work is active.

Managed processes add `role`, `managerId`, and `pid` to `/status`.
`GET /status/metrics` is available only on a manager or managed worker and
reports CPU seconds, sample time, logical CPU count, resident/system memory,
thread count, uptime, and disk read/write byte counters for that process (not
its children). Disk counters are null when unavailable.
`GET /status/logs?offset=0` is available only on a managed worker; use the
returned byte offset to read the next UTF-8-safe log chunk.

`GET /{sport}/predictions/schedule` serves the recent/upcoming game schedule
from that sport's balldontlie `games_*.json` files and, when present, odds
snapshots. `lookbackDays` defaults to 7. Schedule data includes recent-game
validity and data timestamps; odds are DraftKings head-to-head prices when
available. The route selects the latest season that has started and rejects a
lookback window that reaches before that season's first game. NBA schedules
use NBA team-name canonicalization.

## Concepts

### How a network is trained

A network is a classifier. Its inputs are one team's season statistics for one
year, and its outputs are probabilities over a fixed set of classes that
describe how far the team went in the tournament (seven classes for NCAA
basketball and six for MLB, NFL, CFB, and NBA). Training teaches the network to
predict that outcome from the statistics.

Every request names two disjoint sets of years:

- **Training years**: labeled seasons the network learns from.
- **Evaluation years**: labeled seasons held back to measure how well the
  finished network generalizes. The evaluation dataset is prepared before the
  epoch loop, but is not used for model updates or scored until training
  reaches its target.

Training works like this:

1. The data for the training years is loaded and normalized (the fitted
   normalization is saved with the network).
2. A layout is chosen (`networkStructureAlgorithm`, see
   [Network layout](#live-training-requests)) and the network is trained for
   up to `maxNumberOfTrainingEpochs` epochs.
3. Every `networkEvaluationIndex` epochs the network is scored on the training
   data. Training stops early once the training error is below
   `maxNetworkError`.
4. Only if training reached that target, the network is scored once on the
   evaluation years.
5. The network is saved only if its evaluation accuracy (as a percentage) is at
   least `networkPerformanceThreshold`. Otherwise it is discarded.

A network that cannot reach the training error target, or that trains well but
evaluates poorly (overfitting), is therefore never persisted. Only networks that
pass both gates become candidates for simulations.

### Batch training

Network quality depends heavily on random initial weights, so one training run
is a poor guide. **Batch mode** trains many networks with the same settings and
keeps only the good ones. This is the normal way to build the pool of networks
used for tournament simulations.

`POST /{sport}/networks/batch` accepts the same fields as a single training
request plus `numberOfBatchIterations`:

```json
{
  "yearsToTrainNetwork": [2011, 2012, 2013],
  "yearsToEvaluateNetwork": [2010],
  "numberOfBatchIterations": 900,
  "networkStructureAlgorithm": "TAPERED_TREE",
  "numberOfHiddenLayers": 7,
  "maxNumberOfTrainingEpochs": 1000,
  "maxNetworkError": 0.10,
  "networkPerformanceThreshold": 50,
  "shuffle": true
}
```

(See `tests/integration/requests/` for complete requests.) The server replies
`202 Accepted` with a `batchTrainingRunId` and keeps working in the background.
Progress and the final summary are logged by the server and exposed through
the process-local `/status` run snapshot.

How a batch behaves:

- **Independent iterations.** Each iteration trains one network exactly as a
  single request would. When `seed` is omitted, each iteration independently
  chooses a random integer from 0 through 1,099,511,627,776, inclusive; repeats
  are possible.
  For reproducibility, an explicit `seed` uses that seed plus the iteration
  number. A single run uses the explicit seed directly, or chooses a random
  seed in the same range if omitted. Seeds are recorded in saved manifests
  and unsaved training reports.
- **Shuffling.** Set `"shuffle": true` in either request JSON to shuffle
  training rows each epoch; it defaults to `false`. Evaluation rows are not
  shuffled.
- **Only survivors are kept.** Networks are saved as soon as they pass the
  evaluation threshold, so a batch can stop or be cancelled without losing the
  networks already saved.
- **Constant memory.** Training and evaluation datasets and the season data are
  loaded once per batch and reused. Nothing about an iteration (the model,
  results, metrics) is retained once it finishes, so batches of hundreds or
  thousands of iterations do not grow in memory.
- **Run-level statistics.** At the end the server reports counts (saved,
  trained but rejected by evaluation, target not met, failed, cancelled),
  timings, the settings used, and the highest, lowest, mean, and median
  evaluation accuracy across evaluated networks (see
  [Server logging](#server-logging)).

Typical workflow: choose training and evaluation years, run a batch, check the
summary, and repeat with different years or layouts to broaden the pool.
Remember that a saved network can only be used to simulate tournament years
that are not among its own training or evaluation years.

### Tournament simulations

A simulation uses saved networks as an **ensemble** to rank the teams in a
tournament year. Request it with `POST /{sport}/simulations` and a body of
`{"tournamentYear": <year>}`. The server uses every saved network for the sport.
The year must be one listed
by `GET /{sport}/tournamentYears`, which returns a plain list of integers. A year
is listed when its complete tournament season data exists under
`SPORTSNEURD_RESOURCE_ROOT`.

The server works through these steps:

1. **Filter networks up front.** Each requested network's `<id>.json` metadata
   is read, without loading the model, and the network is dropped if:
   - the tournament year is one of its training years or evaluation years
     (using a network on data it has seen would not be a fair prediction),
   - its training and evaluation years overlap or are missing, or
   - the metadata is missing or corrupt, or the sport does not match.

   The server logs one summary of requested, eligible, and dropped networks
   before scoring; individual drops are reported in logs. If no
   network remains, the request fails with a "no valid networks available"
   message.
2. **Score each remaining network.** The network is loaded, the tournament
   year's team statistics are normalized with the network's own saved
   normalization, and it predicts class probabilities for every team. A team's
   distance score from one network is the sum over classes of
   `probability x (class index + tournamentDistanceFactor)`, so networks that
   expect a deeper tournament run produce higher scores.
3. **Combine.** Each team's score is the **sum** of its distance scores across
   all networks that were used. The
   response carries the number used in an `X-Networks-Used` header.
   Because every team is scored by the same networks, summing and averaging
   rank the teams identically; only the reported number differs. Networks that
   were skipped contribute nothing.
4. **Render.** The plugin formats the result. The NCAA 2024 plugin returns a
   CSV ranking with the header `Rank,Team Name,Tournament Score,Average Tournament Score`, highest score
   first. The average is the team's tournament score divided by the number of
   networks used.

For NFL simulations, the server also compares the rankings with historical
playoff results when `<resource_root>/NFL/data/<season>/playoff_results.csv`
exists. The CSV has the header
`Week,Day,Date,Winner/tie,,Loser/tie,Date,PtsW,PtsL`; each game row supplies
the round (`WildCard`, `Division`, `ConfChamp`, or `SuperBowl`), winner, loser,
and scores. The file must contain all four rounds and consistent advancement.
Team names use the same NFL normalization and aliases as season data.

The server log reports the number of networks used and how often the
higher-ranked team won each actual matchup,
by round and overall, plus how many playoff teams are in the top N rankings
(where N is the number of playoff teams), and the champion's and runner-up's
ranks. Ties use the same team-name ordering as the ranking CSV. This is a
retrospective comparison against actual matchups, not a simulated bracket.
The log also displays a predicted bracket as a tree, from the Super Bowl back
to the Wild Card games and byes. Each pick advances the higher-ranked team
into the next predicted matchup, even if it lost in reality. A pick is marked
correct when that team actually advanced in the same round, even if it played
a different opponent. The bracket uses fixed slots reconstructed from the
actual results; it is an approximation, not NFL reseeding, and its later slots
are informed by actual results that were not known before the playoffs.
When the file is absent, invalid, unreadable, or references teams absent from
the rankings, the log explains why the comparison is unavailable. The
simulation still returns its ranking CSV.

Requested network IDs are de-duplicated, so a repeated ID is only counted once.
While the run progresses, the server logs one line per network with that
network's elapsed time, the total elapsed time, and an estimate of the time
remaining (all as `HH:MM:SS`), and it records start, end, and any skip or
failure through the process-local status API. See
[Live training requests](#live-training-requests) for a ready-made client.

## Data handling notes

- Blank numeric season statistics are filled with zero for the supported sports.
- NFL uses 46 offense and defense inputs and excludes defensive rushing yards
  allowed per attempt. Washington's historical names are canonicalized to
  Washington Commanders. NFL simulations produce rankings, not brackets.
- Training smoothing defaults to off; evaluation smoothing defaults to on.
  Request fields override each default independently. When enabled, configured
  sport-specific class multiplicities duplicate examples; MLB has no configured
  multiplicities and is unchanged. Both choices are saved in the model manifest.
- NCAA training and evaluation use only each year's tournament participants.
  Unmatched participants are excluded for the affected year with a warning
  about possible missing aliases or season rows. NCAA tournament inference
  still rejects incomplete joins. Missing participant labels and malformed or
  non-finite statistics remain errors.
- Training season data and participants are cached per sport and year and
  reloaded when their CSV files or the NCAA alias file change. Each batch also
  reuses its assembled training and evaluation datasets, releasing them when
  the batch ends. Tournament season loading remains separate because it
  validates all teams rather than only tournament participants; it is also
  cached per sport and year (invalidated when its CSV or alias files change),
  and each simulation builds its feature matrix once for all networks.
- Saved networks are loaded for inference with `compile=False`. Keras's default
  (`compile=True`) rebuilds the optimizer on every load and leaks memory, which
  made back-to-back simulations grow steadily.
- Batch models use TensorFlow eager execution to avoid accumulating a new
  compiled training graph for every network; this may reduce training
  throughput compared with single-model training. Training and inference use
  direct in-memory batches instead of repeatedly creating Keras data adapters.

## Server logging

**Training.** When training reaches its maximum epochs without bringing
training error below `maxNetworkError`, the server logs the final training
error, target, and training confusion matrix at INFO; evaluation is not run in
this case. Each batch iteration logs the outcome and the evaluation metrics and
confusion matrix at INFO when evaluation ran; otherwise it logs training
metrics and the training confusion matrix.

**Batch iterations.** For each iteration the server logs its position and
remaining count before training, then its outcome, model ID, epoch count, and
stop reason when it finishes, along with the resolved network layout, the
iteration elapsed time, and the cumulative training time. Both times include
data loading, evaluation, and model persistence where applicable; cumulative
time sums attempted iteration durations and excludes time spent waiting in the
batch queue.

**Batch summary.** At the end the server logs a multiline summary:

- `trained` counts returned results that reached the training error target,
  including saved networks and those rejected by evaluation.
- `training_target_not_met` counts networks that reached the epoch limit
  without meeting the target; it does not mean they can never be trained.
- `evaluation_below_threshold` counts trained networks not saved because their
  evaluation accuracy was below the threshold.
- Saved, failed, and cancelled counts, requested and started iterations,
  iterations not started, training and evaluation years, cumulative training
  time, and average time per started iteration. The average includes failed and
  cancelled attempts and is unavailable if no iteration started. Cancellation
  is counted even when detected before an iteration starts. An error after a
  training result is returned may count as a failure as well as a trained or
  saved result.
- The structure algorithm, distinct hidden-layer counts from completed
  iterations, updater, hidden and output activations, L2 regularization lambda,
  and learning rate. Hidden-layer counts are unavailable if no iteration
  completed; user-defined layouts determine their own counts.

**Accuracy statistics.** The summary reports highest, lowest, mean, and median
evaluation accuracy across returned, evaluated networks, including those not
saved because they missed the evaluation threshold. The highest and lowest
include network IDs; when accuracies tie, the first iteration wins. Networks
without evaluation metrics are excluded, and all four values are unavailable
when there are no evaluations. The summary reports `evaluatedNetworks`, `highestAccuracy` and `lowestAccuracy`
with the network ID and accuracy, plus `meanAccuracy` and `medianAccuracy`.
Accuracy values are fractions from 0 to 1, while the log displays percentages.
An unsaved network ID is not a saved model.

**Simulations.** See [Tournament simulations](#tournament-simulations): a
summary of dropped networks is logged first, then one progress line per
network scored.

## Checks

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

The test suite uses synthetic datasets and controlled backends for training,
evaluation, tournaments, and persistence.

## Season data downloads

`POST /admin/downloads?sport=nfl&season=2008,2009` starts a background job and
returns `202` with a `jobId`. `season` accepts a comma-separated list of years (for example
`2008,2009`) or the special value `ALL`, which covers 2000 through the current year inclusive.
Mixing `ALL` with years is rejected with `400`. The request does not send a season type to
the BALLDONTLIE API. Poll
`GET /admin/downloads/{jobId}` for `state`, `seasons`, `filesWritten`,
`failedRequests`, `failedTeams` (each entry has `season`, `teamId`, `abbreviation`, and `error` for a games file that still needs a manual download), `lastError`, and `elapsedSeconds` (live while running, fixed once finished). Only one job runs at a time; a second request
returns `409` with `details.activeJobId`.

For all seasons in the job, the job first fetches the team list from the data provider (balldontlie) once.
Then, for each season, it makes one game request per team.
Requests are spaced at least 15 seconds apart across all jobs (5 requests per minute is the provider limit).
`ALL` takes several hours at this spacing. Season folders are created when missing. Teams are saved to
`<SPORTSNEURD_RESOURCE_ROOT>/<SPORT>/data/teams.json`. If that file does not exist, the new response is written to it.
If it exists and its contents match the new response, it is left unchanged and no archive is written. If it exists
and its contents differ from the new teams response (or are not valid JSON), the existing file is copied to
`teams.json.<YYYYMMDD>`, the run stops before any games request, and the error log lists each difference.
`teams.json` is left unchanged. Games are saved to
`<SPORTSNEURD_RESOURCE_ROOT>/<SPORT>/data/<season>/games_<abbreviation>.json`. An existing games file is moved to
`<season>/archive/games_<abbreviation>.json.<YYYYMMDD>` after the new response validates.
A season folder gets a `NO_DATA` file only when every team request succeeded and every response had an empty `data`
array. When it does, the same folder also gets `NO_DATA.log`, which holds the message
`All responses were empty, applying NO_DATA tag` followed by the last 100 log lines of that download job. A season with
any failed team request gets no `NO_DATA` file. Later runs skip a season that has `NO_DATA`, so
delete that file to retry the season. Empty responses are not an error; a season can have `NO_DATA` while the log
shows successful requests.
The sport folder is the uppercase sport name (for example `NFL`). The API path
uses the lowercase name (for example `/nfl/v1/teams`).
HTTP 400, 401, 404, 406, 429, 500, and 503 stop the job. Connection errors,
timeouts, and other non-2xx responses retry twice. A validation failure stops the
job.

## Live training requests

The automated integration tests use temporary synthetic data and do not require
a running server. The clients under `tests/integration/` send real HTTP
requests to a server that you start separately. Configure
`SPORTSNEURD_RESOURCE_ROOT` to a directory with this layout before starting the
server:

```text
<resource-root>/
  NCAABB/data/<year>/
    BasicSeasonData.csv
    OpponentSeasonData.csv
    AdvancedSeasonData.csv
    AdvancedOpponentSeasonData.csv
    tournament_participant_all.csv
  NCAABB/data/SeasonData-Alias.csv
  MLB/data/<year>/
    <year>-Team-Batting.csv
    <year>-Team-Pitching.csv
    <year>-Team-Fielding.csv
    playoff-results.csv
  NFL/data/<year>/
    Team-Offense.csv
    Team-Defense.csv
    tournament_result.csv
    games_<team-abbreviation>.json
  CFB/data/<year>/
    Offense.csv
    Defense.csv
    SpecialTeams.csv
    playoff_results.csv
  NBA/data/<year>/
    Team-Stats.csv
    Opponent-Stats.csv
    Advanced-Stats.csv
    Playoff-Participant-ALL.csv
    games_<team-abbreviation>.json
```

Provide files for every requested training and evaluation year. The sample
requests list their training and evaluation years in the request JSON. NCAA,
MLB, and CFB use schema-defined year lists; NBA and NFL enumerate numeric
season directories. Training/tournament year endpoints report only years whose
required files and participant joins are usable.

Start the app in one terminal:

```sh
SPORTSNEURD_RESOURCE_ROOT=/path/to/resources uv run sportsneurd
```

In another terminal, run one of the sample requests:

```sh
uv run python tests/integration/training_client.py \
  --sport ncaabb \
  --request tests/integration/requests/ncaabb-training.json

uv run python tests/integration/training_client.py \
  --sport mlb \
  --request tests/integration/requests/mlb-training.json

uv run python tests/integration/training_client.py \
  --sport nfl \
  --request tests/integration/requests/nfl-training.json
```

For an NCAABB batch request, run the batch client:

```sh
uv run python tests/integration/batch_training_client.py \
  --sport ncaabb \
  --port 8287 \
  --request tests/integration/requests/ncaabb-batch-training.json
```

To run a tournament simulation using every saved network for the selected
sport, specify a tournament year listed by `/{sport}/tournamentYears`:

```sh
uv run python tests/integration/simulation_client.py \
  --sport ncaabb \
  --port 8287 \
  --tournament-year 2024
```

The client gets saved network IDs from `/{sport}/networks`, then posts them with
the selected year to `/{sport}/simulations`. It prints the returned ranking CSV
to standard output; pass `--base-url` to use a different server. The completion
message reports the networks actually used, taken from the response's
`X-Networks-Used` header, out of the number requested.

A saved network is skipped (with a warning log) for a simulation when the
tournament year is one of its training or evaluation years, or when those years
overlap or are missing from its manifest. This is decided from each network's
`{id}.json` metadata before any model is loaded. A single summary reports the
number dropped before scoring begins. If no eligible network remains, the
request fails with a "no valid networks available" message.

The batch endpoint responds with `202 Accepted` and a `batchTrainingRunId`
after the work is accepted; training continues in the server. By default, the
batch client prints the response and returns immediately. Use `--wait` to poll
`/status` until the run finishes; in this mode it exits unsuccessfully
if the batch fails, is cancelled, or the timeout expires. `--timeout` sets the
deadline in seconds, and `--poll-interval` controls status checks while waiting.
Use `--port` to set the server port separately; it overrides any port in
`--base-url`. Adjust the sample request for the intended workload.

To see how saved networks are distributed across years (for example, to find
gaps to train more networks for), run the summary client:

```sh
uv run python tests/integration/network_summary_client.py --sport ncaabb
```

It calls `GET /{sport}/networks/summary` and prints the total number of
networks, the number of networks per training year and per evaluation year, and
the number of networks per *exact* collection of training years and of
evaluation years (`[2016, 2017, 2022]` and `[2016, 2017, 2022, 2023]` are
counted separately). Use `--json` for the raw response, and `--base-url`,
`--port` and `--timeout` as with the other clients.

Both training clients default to `http://127.0.0.1:8287`; pass `--base-url` to target
another server. Both support `--training-years` and `--evaluation-years`
overrides. The year fields accept either JSON integer arrays or
comma-separated strings. To try several training years, for example:

```sh
uv run python tests/integration/training_client.py \
  --sport ncaabb \
  --request tests/integration/requests/ncaabb-training.json \
  --training-years "2022,2023" \
  --evaluation-years "2021"
```

Training and evaluation year sets must be non-empty, disjoint, supported by
the selected sport, and present in the configured resource tree. The client
prints a persisted descriptor when a model qualifies, or the unsaved training
report (`networkSaved: false`, with all of the run's metrics and confusion
matrices) when training completes below the persistence threshold.

Training and evaluation are separate phases.

**Network layout.** `networkStructureAlgorithm` is required and is one of
`HOUR_GLASS`, `TAPERED_TREE`, `USER_DEFINED`, or `USER_DEFINED_RAND`.
`HOUR_GLASS` and `TAPERED_TREE` generate a seeded layout and require
`numberOfHiddenLayers` of at least 3 (`networkLayout` is ignored).
`USER_DEFINED` and `USER_DEFINED_RAND` require `networkLayout`, for example
`64x256x32x7` (`numberOfHiddenLayers` is ignored). Missing or invalid values
return `400`.

**Training phase.** Every `networkEvaluationIndex` epochs (and at the final
epoch) the network is scored on the **training data only**. Training stops as
soon as `training_error` (`1 − macro recall` on the training data) is below
`maxNetworkError`, or after `maxNumberOfTrainingEpochs`. Evaluation data is
loaded and transformed before the epoch loop, but it is not used for training
or scored during this phase. At `DEBUG` logging, the server emits
`Training progress` lines at reporting intervals and training checks.
`reportingInterval` is an optional positive integer; if omitted, a line is
eligible at every 10% of `maxNumberOfTrainingEpochs` (every epoch when there
are fewer than ten). It only controls reporting, never stopping. Each line
shows:

- `training_loss`: Keras's cross-entropy loss for the latest epoch (not a
  percentage).
- `training_error` and `training_accuracy`: the network re-scored on the
  training data. `training_error` is compared with `max_network_error`.
- `decision`: `continue`, `monitoring_only` (a report between checks),
  `early_stop`, or `maximum_epochs_reached`.

**Evaluation phase.** Only if training stopped because `maxNetworkError` was
reached, the network is scored once on the evaluation years and a
`Network evaluation` line prints `eval_error`, `eval_accuracy`,
`eval_precision`, `eval_recall`, `eval_f1`, and `eval_composite_percent`. The
model is saved only if evaluation accuracy multiplied by 100 is at least
`networkPerformanceThreshold` (`qualifies_for_persistence=True`). If the epoch
limit is reached first, no evaluation runs and the model is discarded.

Rate values are fractions from 0 to 1; percentage fields and `training_loss`
are not. A low training error with a high evaluation error indicates
overfitting. The model and correlation IDs distinguish concurrent requests.

NCAA alias CSV rows may list several aliases for a source name, and names may
share aliases across rows. The loader groups linked names deterministically:
it chooses the alphabetically first source with a blank alias, or the
alphabetically first name if none has a blank alias. Matching is case-sensitive
after trimming whitespace, removing `*`, and trimming trailing periods. If
multiple season rows resolve to the same team, the parser rejects the duplicate.

# System and Domain Behavior Specification

This document defines the active application and ML behavior. It is normative
together with [the master specification](design-spec.md).

## 1. Application boundaries

### 1.1 Required logical components

The implementation MUST provide equivalents of:

1. **Sport schemas and data repositories** — a registered sport schema
   supplies its ordered feature names, output-class order, schema version,
   and declared year ranges. Sport-specific filesystem adapters parse season
   and participant inputs. The active modules are NCAABB, MLB, NFL, CFB, and
   NBA.
2. **Filesystem dataset provider** — reads and parses season/participant
   files from configured roots and caches parsed data using file signatures.
   It is an internal service, not an HTTP API.
3. **Model repository** — stores and retrieves versioned artifacts and their
   descriptors/indexes; lists metadata without loading model weights.
4. **Training and batch services** — prepare datasets, construct/train/
   evaluate models, apply thresholds, and persist only results that qualify
   for storage; unsaved model state is discarded.
5. **Evaluation and tournament services** — evaluate a persisted model on a
   requested year, or check model/year eligibility, obtain season vectors,
   call inference, aggregate scores, and emit a ranking CSV.
6. **Status and admin services** — report process-local run lifecycle and
   progress; provide the configured season-data and odds-download workflows.
   Status is not a durable management-event store.
7. **ML backend adapter** — translates a resolved network specification and
   numeric arrays to a selected ML library and returns a framework-neutral
   model handle, predictions, and training/evaluation information.

Each component MUST have a narrow interface and injectable dependencies.
Sport-specific data adapters depend on shared domain types; shared training,
evaluation, and tournament services MUST NOT import parser details or assume
a sport's feature/output dimensions.

### 1.1.1 Resource-efficient execution

Memory, native runtime resources, and repeated I/O are operationally critical
for long-running training, evaluation, and tournament simulation.
Implementations MUST:

- retain and reuse parsed season and participant collections for repeated
  work on the same sport and year; the provider invalidates cached entries
  when their tracked file signatures change;
- prepare reusable training/evaluation inputs outside repeated epoch work and
  prepare a tournament's team feature matrix once per request, rather than
  rebuilding it for each model; preserve stable ordering and each model's
  own fitted preprocessor;
- promptly release per-iteration and per-model objects and any native backend
  resources after use, including on failure or cancellation. Use
  runtime-appropriate collection or disposal mechanisms where needed, without
  disrupting other active requests or retaining obsolete model handles;
- choose backend-appropriate training and inference operations that avoid
  repeated creation of unnecessary execution pipelines, temporary collections,
  and optimizer state. Bound intermediate inference batches where appropriate
  and load inference-only artifacts without training state when supported;
- preserve training, prediction, preprocessing, and error semantics under
  these optimizations, and verify resource use under representative repeated
  workloads. Runtime garbage collection does not by itself guarantee that
  native memory is returned to the operating system.

### 1.2 Sport extension contract

The framework hosts five registered sport schemas: `NCAABB`, `mlb`, `nfl`,
`cfb`, and `nba`. Each schema declares feature order, output classes, version,
and year ranges. Shared dataset assembly and training/evaluation/simulation
services consume these schemas, and data parsing is supplied through the
filesystem dataset provider. The Keras implementation is isolated behind a
model-backend protocol; generic services do not depend on Keras model types.

Every sport module MUST declare and register:

- a unique stable sport identifier and display name;
- its typed season-record model and versioned ordered feature schema;
- its feature schema and, for supervised classifiers, target-label range,
  output-class order, and output dimension;
- its data repositories/parsers, supported years, aliases, and data-quality
  rules;
- supported application capabilities and sport-specific HTTP route family.

The generic training, evaluation, model lifecycle, persistence, and
backend-adapter workflows consume these declared contracts rather than branch
on sport names. Model manifests bind artifacts to their sport identifier,
feature-schema version/hash, output classes, and model specification. A model
for one sport MUST NOT be loaded or scored with another sport's schema.

Register NCAABB, MLB, NFL, CFB, and NBA as production modules. Their different
feature widths and output-class counts pass through the same generic
workflows. Run the sport-extension contract suite against all five modules,
plus a synthetic module. The current provider supports participant-based
training and ranking simulation for each registered sport.

Registered sport schemas and declared year ranges:

| Sport | Ordered inputs | Ordered outputs | Declared season years | Declared training years | Simulation years |
|---|---:|---:|---|---|---|
| NCAA men's basketball (`NCAABB`) | 64 | 0–6 | 2009–2018, 2020–2025 | 2010–2018, 2020–2025 | Directories with required season-stat files |
| MLB (`mlb`) | 78 | 0–5 | 2009–2023 | 2010–2022 | Directories with required season-stat files |
| NFL (`nfl`) | 48 | 0–5 | 2009–2023 | 2009–2026* | Directories with required season-stat files |
| College football (`cfb`) | 62 | 0–5 | 2010–2026 | 2010–2026 | Directories with required season-stat files |
| NBA (`nba`) | 51 | 0–5 | 2008–2026 | 2008–2025* | Directories with required season-stat files |

* NFL and NBA training-year discovery is based on numeric data directories
  with required files and is not capped at the schema's listed range.

MLB composes `Team-Batting.csv`, `Team-Pitching.csv`, and
`Team-Fielding.csv` into one team-season record. Their respective row widths
are 29, 36, and 19 fields, each with one header row; the playoff-result file
contains team and victory count. NBA combines team, opponent, and advanced
statistics with two games-derived ratios. NFL combines offense/defense data
with two games-derived ratios. CFB combines offense, defense, and special
teams data with playoff-rank labels. Detailed file and feature contracts are
specified in sections 2.6–2.9.

Tournament years are not activated through sport-specific plugins. The
filesystem provider discovers year directories with required season files;
the API returns available years and ranking simulations score those season
rows. NFL additionally logs a retrospective playoff comparison when its
playoff-results file is present.

### 1.3 Core domain objects

- **Season record:** sport, year, canonical team name, and a finite ordered
  feature vector. Year/team is unique after alias resolution.
- **Tournament participant:** year, canonical team name, and integer class
  label (victories or sport-specific playoff-rank mapping).
- **Network descriptor:** stable model ID, sport/model type, resolved input
  and output dimensions, architecture, training/evaluation years,
  preprocessing and optimization choices, runtime controls, metrics, and
  training/persistence timestamps. The wire fields are listed in the
  interface specification.
- **Model artifact:** backend-specific serialized weights plus a backend-neutral
  manifest and descriptor. A model handle couples the loaded artifact with
  its descriptor and fitted preprocessor.
- **Training result:** final metrics, stopping reason, threshold decision, and
  outcome. Training failure, valid-but-below-threshold completion, and
  successful persistence MUST be distinct outcomes. A model descriptor or
  handle is returned only for a qualifying model that has been persisted;
  below-threshold model state is discarded, but its metrics are still reported.
- **Run status:** run type, sport, correlation ID, start/end timestamps,
  current activity/progress, outcome, and optional result. Status is held
  in-process and can be dismissed after completion.

## 2. Sport data contracts

### 2.1 Resource layout

The filesystem dataset provider resolves sport data below a configured base
directory, using this layout:

```text
<base>/<SPORT>/data/<YEAR>/<file>
<base>/<SPORT>/data/<sport-level-file>
<base>/Networks/<SPORT>/<model-artifact>
```

`SPORT` is the uppercase sport code, such as `NCAABB`, `MLB`, `NFL`, `CFB`,
or `NBA`. The
Python implementation uses `<resource-root>/Networks/<SPORT>/<uuid>.model.keras`
and `<resource-root>/Networks/<SPORT>/<uuid>.json` for the model and its JSON
network report/manifest. Networks are discovered by scanning those JSON files;
no database indexes them. All data and model reads/writes MUST go through the
in-process provider/repository interfaces.

The simulation contract is ranking-only and does not use tournament templates.
It ranks every team in the selected season-stat data. The NCAA alias file is
`NCAABB/data/SeasonData-Alias.csv`. Do not assume external data files exist in
this source repository.

The configured base directory is the directory that *contains* the sport
directories (it is not itself a sport directory). Pointing it one level too
deep or too shallow is a common deployment mistake. Parsers report source
paths for malformed or missing inputs; the missing NCAA alias-file diagnostic
currently reports its name relative to the sport data directory. Runtime CSV
resources are external deployment inputs, and tests use synthetic fixtures.

### 2.2 Available years

The NCAABB schema declares season years 2009–2018 and 2020–2025 and
participant/training years 2010–2018 and 2020–2025. The MLB schema declares
season years 2009–2023 and training years 2010–2022. CFB declares both ranges
as 2010–2026. NFL declares season years 2009–2023; NBA declares 2008–2026.
For NFL and NBA, the active provider discovers training-year candidates from
numeric data subdirectories without a fixed year cap. For every sport,
training-year listing checks required files and parses the data before
returning a year. The 2019 NCAABB tournament has no participant entry.

Tournament-year listing checks which data directories contain the sport's
required season-stat files; it does not consult a plugin registry or require
participant-result files. Runtime deployment contents therefore determine
which season years can be listed and simulated. A simulation validates the
season data before inference and returns a team ranking.

### 2.3 CSV parsing and merge behavior

For each configured season year, parse and join four files by normalized team
name:

| File | Expected columns | Header rows skipped | Data fields consumed |
|---|---:|---:|---|
| `BasicSeasonData.csv` | 38 | 2 | rank, team, games, record, win percentage, ratings, conference/home/away records, scoring, and basic team statistics |
| `OpponentSeasonData.csv` | 38 | 2 | team name and opponent statistics |
| `AdvancedSeasonData.csv` | 34 | 2 | team name and advanced team statistics |
| `AdvancedOpponentSeasonData.csv` | 34 | 2 | team name and advanced opponent statistics |

The implementation MUST preserve CSV quoting semantics. Strip surrounding
whitespace and the source `*` marker from team names. For numeric season
statistics, map blank or whitespace-only fields to zero and remove `%` before
numeric conversion. Reject malformed or non-finite nonblank values with
file/row/column context. This zero-filling rule does not apply to missing
team rows, team names, or tournament participant labels.
CSV header rows are skipped; their names and contents are not validated.
Data fields are interpreted by position, so input columns must retain the
documented order.

Selected rows with unexpected column counts MUST fail the load and identify
the file, expected and actual counts. A season record assembled from any subset
must be checked for completeness before it is eligible for training or
inference. For NCAA training and evaluation, read the year's tournament
participants first and process season statistics only for those teams, resolving
aliases before selection. Exclude participants that do not join across the four
files for the affected year and log their names, year, missing files, and
guidance to check aliases or data rows. Nonparticipant rows do not affect the
dataset. Tournament inference MUST reject incomplete joins.

The alias CSV may begin with any number of comment lines (first non-blank
character `#`) and then has one
header row. The first column identifies the source team name and the second
column, when present and non-blank, is a name alias. The loader keeps a
**list** of aliases per source name, and the same season record is stored under
every one of them. A team therefore MAY have any number of aliases, across any
number of rows: the data provider renames teams from year to year (for example
`Alabama State`, `Alabama State NCAA`, and `Alabama St`), and the alias file
accumulates every name ever used. Several source names may also share an alias.
A row with a blank second column, or no second column, means the source name is
valid as is.

Alias parsing MUST NOT model aliases as a one-to-one mapping or fail merely
because one name appears in several rows with different aliases.
Treat all names linked by alias rows as one team, and resolve them to one
deterministic canonical name (for example, the lexicographically first name
that has a blank-alias row, otherwise the lexicographically first linked name).
The result MUST NOT depend on row order. Case/whitespace policy MUST be
explicit. Alias resolution MUST fail validation when two different season
records resolve to the same canonical team for a year. For NCAA training and
evaluation, exclude unmatched participants for the affected year with a
warning that identifies the team and year and suggests checking aliases and
season rows. A dataset with no participant examples MUST fail. A missing alias
file MUST be reported with the resolved path that was searched.

Participant CSV files have one header row and exactly two fields per
non-empty row: team name and victory count. Remove surrounding whitespace,
the `*` marker, and the source trailing period convention from participant
names. Parse the victory count as an integer in the supported label range.
Duplicate participant rows for a year/team MUST be rejected or handled by an
explicitly tested conflict policy.

### 2.4 Feature schema `ncaabb-season-v1`

Training and inference MUST use this exact 64-element order until a new
versioned schema is introduced. Feature order is model data: never alphabetize
or derive it from map iteration order.

| Index | Feature |
|---:|---|
| 0 | team win percentage |
| 1 | simple rating system |
| 2 | strength of schedule |
| 3 | team points scored per game |
| 4 | opponent points scored per game (from basic stats) |
| 5 | team field goals per game |
| 6 | team field-goal attempts per game |
| 7 | team field-goal percentage |
| 8 | team three-pointers per game |
| 9 | team three-point attempts per game |
| 10 | team three-point percentage |
| 11 | team free throws per game |
| 12 | team free-throw attempts per game |
| 13 | team free-throw percentage |
| 14 | team offensive rebounds per game |
| 15 | team total rebounds per game |
| 16 | team assists per game |
| 17 | team steals per game |
| 18 | team blocks per game |
| 19 | team turnovers per game |
| 20 | team personal fouls per game |
| 21 | opponent points scored per game (again, as emitted by the feature mapper) |
| 22 | opponent field goals per game |
| 23 | opponent field-goal attempts per game |
| 24 | opponent field-goal percentage |
| 25 | opponent three-pointers per game |
| 26 | opponent three-point attempts per game |
| 27 | opponent three-point percentage |
| 28 | opponent free throws per game |
| 29 | opponent free-throw attempts per game |
| 30 | opponent free-throw percentage |
| 31 | opponent offensive rebounds per game |
| 32 | opponent total rebounds per game |
| 33 | opponent assists per game |
| 34 | opponent steals per game |
| 35 | opponent blocks per game |
| 36 | opponent turnovers per game |
| 37 | opponent personal fouls per game |
| 38 | team pace |
| 39 | team offensive rating |
| 40 | team free-throw attempt rate |
| 41 | team three-point attempt rate |
| 42 | team true-shooting percentage |
| 43 | team total-rebound percentage |
| 44 | team assist percentage |
| 45 | team steal percentage |
| 46 | team block percentage |
| 47 | team effective field-goal percentage |
| 48 | team turnover percentage |
| 49 | team offensive-rebound percentage |
| 50 | team free throws per field-goal attempt |
| 51 | opponent pace |
| 52 | opponent offensive rating |
| 53 | opponent free-throw attempt rate |
| 54 | opponent three-point attempt rate |
| 55 | opponent true-shooting percentage |
| 56 | opponent total-rebound percentage |
| 57 | opponent assist percentage |
| 58 | opponent steal percentage |
| 59 | opponent block percentage |
| 60 | opponent effective field-goal percentage |
| 61 | opponent turnover percentage |
| 62 | opponent offensive-rebound percentage |
| 63 | opponent free throws per field-goal attempt |

Index 21 duplicates the concept at index 4 in the feature mapper. Preserve it in
`ncaabb-season-v1` for existing model/schema compatibility; removing or changing it
requires a new feature-schema version and retraining.

Labels are the participant's integer number of tournament victories, encoded
as one of seven classes in ascending order `[0, 1, 2, 3, 4, 5, 6]`. The
training matrix shape is `(examples, 64)` and target representation is
backend-adapter-owned but MUST represent those same seven mutually exclusive
classes. Inference output position `i` MUST correspond to class `i`.

### 2.5 Data assembly for training/evaluation

For each requested year, iterate participant rows, look up the matching
season record, emit its feature vector and class label, then concatenate years
in deterministic year/team order. Shuffling is off by default. When enabled,
only training examples are shuffled, reproducibly from the run seed;
evaluation and inference ordering remain stable.

When NCAABB smoothing is enabled, these are the additional copies per row:

| Victory label | Extra copies |
|---:|---:|
| 1 | 1 |
| 2 | 3 |
| 3 | 7 |
| 4 | 15 |
| 5 | 31 |
| 6 | 63 |
| other | 0 |

These counts include the original row, so labels 1–6 have total multiplicity
`2^label`; label 0 is not duplicated. Training smoothing defaults off and
evaluation smoothing defaults on in the API settings. The settings are
independently configurable per request and recorded in a persisted model
manifest. NFL and CFB use multiplicities `(1, 1, 1, 2, 2, 2)` for labels
0–5; NBA uses `(1, 2, 4, 8, 14, 14)`. MLB declares no smoothing
multiplicities, so its dataset remains unchanged when smoothing is requested.
Class weighting is not used as a substitute for smoothing.

### 2.6 MLB data contract

The MLB module loads team batting, pitching, and fielding files for each
available season year and joins their rows by canonical team name. Each file
has one header row; the row widths are 29, 36, and 19 columns respectively.
The playoff-result file has two fields per participant row: team name and
number of victories. The schema declares season-stat years 2009–2023 and
playoff participant/training years 2010–2022.

Provider-defined aggregate rows MUST be excluded from team records in parsed
season data. Blank or whitespace-only numeric season statistics MUST be
filled with zero. Nonblank malformed or non-finite values, missing team rows,
team names, and participant labels remain validation errors.

The ordered `mlb-season-v1` feature schema has 78 values, grouped and ordered
as follows:

- Batting (28): `numBat`, `batAge`, `rPerG`, `gamesBat`, `plateAppear`,
  `atBat`, `runs`, `hits`, `doubles`, `triples`, `hr`, `rbis`, `sb`,
  `caughtStealing`, `bb`, `so`, `ba`, `obp`, `slg`, `ops`, `ops_plus`, `tb`,
  `gdp`, `hbp`, `sh`, `sf`, `ibb`, `lob`.
- Pitching (35): `numPitchers`, `pAge`, `rallPerG`, `win`, `loss`, `wlpct`,
  `era`, `gamesPitch`, `gs`, `gf`, `cg`, `tSho`, `cSho`, `sv`, `ip`, `ha`,
  `ra`, `er`, `hra`, `walks`, `intWalks`, `soP`, `hbpP`, `bk`, `wp`, `bf`,
  `era_plus`, `fip`, `whip`, `h9`, `hr9`, `bb9`, `so9`, `soPerW`, `lobP`.
- Fielding (15): `numFld`, `rapg`, `defEff`, `inn`, `ch`, `po`, `assist`,
  `errors`, `dp`, `fldPct`, `rTot`, `rTotYr`, `rdrs`, `rdrsYr`, `rgood`.

The 78 feature values plus one target label form a 79-value supervised row.
The module declares six output classes in ascending order, `0` through `5`;
the parser rejects labels outside that declared range. Do not treat the
training-row width as the model input width.

Canonicalize team names consistently across all three season files and the
playoff-result file using the sport's built-in and supplied alias rules. The
active fielding parser maps `errors` from the CSV `E` column; this mapping is
covered by parser tests.

### 2.7 NFL data contract

The NFL module reads `Team-Offense.csv` and `Team-Defense.csv` from the season
year directory. Each file has two header rows and exactly 28 fields per data
row. The participant file is `tournament_result.csv`, with one header row and
two fields per data row: team name and integer playoff-victory label. The
schema declares season years 2009–2023 and training years 2009–2026, but the
provider discovers training candidates from numeric data subdirectories
without a fixed cap. A year is usable only when all required files and matching
team records (including games files) are present.

Trim team names, remove `*` and `.`, and canonicalize historical names
consistently across season files, participants, and games. Aliases include
Oakland Raiders to Las Vegas Raiders, San Diego Chargers to Los Angeles
Chargers, St Louis Rams to Los Angeles Rams, and Washington Redskins and
Washington Football Team to Washington Commanders. Join offense and defense by
canonical team name. Reject duplicate canonical teams, missing or incomplete team joins,
missing labels, and invalid or non-finite numeric values. Exclude
provider-defined aggregate rows. Blank numeric season values are zero;
percentage fields accept a trailing `%` without dividing by 100.

The ordered `nfl-season-v2` schema contains 48 inputs: the 46 CSV-derived
inputs below, followed by two games-derived inputs. The following column
indices are zero-based, and team name is column 1 in each season file:

| Group | Ordered feature names | Source columns |
|---|---|---|
| Offense (25) | `pointsFor`, `yards`, `yardsPerPlay`, `plays`, `turnovers`, `fumblesLost`, `firstDowns`, `completedPasses`, `passAttempts`, `ydPassing`, `passingTd`, `interceptions`, `netYdPerPassAtt`, `passing1d`, `rushingAtt`, `rushingYd`, `rushingTd`, `rushingYdPerAtt`, `rushing1d`, `penalties`, `penaltyYd`, `firstDownsByPenalty`, `driveScorePct`, `driveOffensiveToPct`, `expectedPtsByAllOffense` | 3, 4, 6, 5, 7–27 |
| Defense (21) | `pointsAgainst`, `yardsAgainst`, `takeaways`, `yardsPerPlayAgainst`, `playsAgainst`, `firstDownsAgainst`, `completedPassesAgainst`, `ydPassingAgainst`, `passingTdAgainst`, `picks`, `netYdPerPassAttAgainst`, `passing1dAgainst`, `rushingYdAgainst`, `rushingTdAgainst`, `rushing1dAgainst`, `penaltiesAgainst`, `penaltyYdAgainst`, `firstDownsByPenaltyAgainst`, `driveScorePctAgainst`, `driveOffensiveToPctAgainst`, `expectedPtsByAllDefense` | 3, 4, 7, 6, 5, 9, 10, 12–16, 18, 19, 21–27 |

Neither defense column 17 nor column 20 is a model input; rushing yards
allowed per attempt is not included in the schema. Offense and defense remain
separate inputs, including the offensive rushing-yards-per-attempt value.

Games-derived inputs (2): `homeWinLossRatio` and `awayWinLossRatio`. They are
computed per team, not per game, from the team's BDL games file
`games_<ABBR>.json` in the season year directory (`<resource-root>/NFL/data/<year>/`).
The file's `data` array lists every game the team played that season. The
team's canonical name is read from the `full_name` field of its games, then
canonicalized with the same aliases as the CSV names. Only games with
`status_state` equal to `final` are counted. A game is a win for the team when
its score is higher than the opponent's. Under the active parser, equal scores
are counted as losses for both teams. Scores must be integers for final games.

- `homeWinLossRatio` = W / (W + L) over final games where the team is the home team.
- `awayWinLossRatio` = W / (W + L) over final games where the team is the visitor.
- If W + L is 0 for a side, that value is `0.0`.

A team in the CSV data without a games file is an error. These inputs are
calculated after the CSV season data is read and before each training run,
and are appended to each team's feature vector for both training and
tournament data.

The label is separate from the 48 input values. The six output classes are
ordered integer playoff-victory labels `0` through `5`; validate labels and
the actual authorized participant data against that range.

Smoothing applies to evaluation data by default and is not applied to training
data by default. When enabled for an NFL dataset,
add one duplicate row for each participant with a label of at least 3.
Training and evaluation smoothing are configured independently; record the
choices in the manifest and preserve the original source records.

NFL simulations produce the shared ranking CSV. Available years are discovered
from season-stat files rather than a registered plugin list. When a
`playoff_results.csv` is present, the service also logs a retrospective
playoff-bracket comparison; this comparison does not change the ranking
response or model scores.

### 2.8 CFB data contract

The CFB module reads three season files from the season year directory:
`Offense.csv`, `Defense.csv`, and `SpecialTeams.csv`. The participant file is
`playoff_results.csv` in the same directory. Season files have one group-label
row, one header row, and data rows that start on the third row. The season
year is the directory name. The season manifest and training manifest are both
2010–2026. A year is usable for training or evaluation only when all four files
are present and every participant has a matching season record.

Columns are read by position. Team name is column 1 in each season file.
Offense and Defense have exactly 25 fields per row and Special Teams has
exactly 21. Columns 0–2 (rank, school, games played) are not model inputs.
Columns 3 onward are statistics. Blank numeric values are zero; rows with
unexpected widths are rejected.

The `cfb-season-v1` schema contains 62 inputs: 22 offense (`off` prefix),
22 defense (`def` prefix), and 18 special-teams (`st` prefix). Feature names
are declared in `sports/cfb/module.py`. The participant file is read with one
header row. Only rows whose column 1 is `Final` are used. Column 2 is the
playoff rank label and column 3 is the team name. All other columns are
ignored. Each year must have exactly 25 Final rows. Ranks are integers from 1
to 25. Tied ranks are allowed. A year with a tie may have no next rank value.

Team names are trimmed. A trailing `(W-L)` record is removed. These aliases
apply: `Texas Christian` to `TCU`, `BYU` to `Brigham Young`, and
`Nevada-Las Vegas` to `UNLV`. Reject duplicate teams, missing season joins,
and invalid numeric values.

Only teams with a Final rank label are training rows. Teams without a label are
excluded, not defaulted. Playoff ranks map to labels as follows: rank 1 to 5,
rank 2 to 4, rank 3 to 3, ranks 4–6 to 2, ranks 7–12 to 1, and ranks 13–25 to
0. The output classes are 0 through 5. Higher labels are stronger, so
simulation scoring (higher index is stronger) ranks label 5 first.

Smoothing multiplicities are (1, 1, 1, 2, 2, 2) for labels 0 through 5. Smoothing
applies to evaluation data by default. Training smoothing is disabled by default.

CFB supports training, evaluation, and tournament simulation with the shared
ranking contract. A year may be used for training or simulation when its season
data and participant file are usable. A network cannot use the same year for
both training and evaluation.

### 2.9 NBA data contract

The NBA module loads `Team-Stats.csv`, `Opponent-Stats.csv`,
`Advanced-Stats.csv`, `Playoff-Participant-ALL.csv`, and one or more
`games_<ABBR>.json` files from each year directory. Team and opponent files
have one header row and 25 fields per data row; the advanced file has two
header rows and 31 fields per data row. Team names are read from column 1 in
the statistics files. Historical aliases
are applied before joining statistics, participant rows, and games data:
New Jersey Nets to Brooklyn Nets; New Orleans Hornets and New Orleans/Oklahoma
City Hornets to New Orleans Pelicans; Charlotte Bobcats to Charlotte Hornets;
LA Clippers to Los Angeles Clippers; Seattle SuperSonics to Oklahoma City
Thunder; and Vancouver Grizzlies to Memphis Grizzlies.

The ordered `nba-season-v2` feature schema has 51 values:

- Shared (2): `nba_win_loss_percentage`, `nba_simple_rating_system`.
- Team (19): `team_rank`, `team_games`, `team_minutes_played`,
  `team_field_goals`, `team_field_goal_attempts`, `team_three_pointers`,
  `team_three_point_attempts`, `team_two_pointers`,
  `team_two_point_attempts`, `team_free_throws`,
  `team_free_throw_attempts`, `team_offensive_rebounds`,
  `team_defensive_rebounds`, `team_assists`, `team_steals`, `team_blocks`,
  `team_turnovers`, `team_personal_fouls`, `team_points`.
- Opponent (19): same order as the team group, with the `team_` prefix
  replaced by `opponent_`.
- Advanced (9): `team_age`, `team_wins`, `team_losses`,
  `team_pythagorean_wins`, `team_pythagorean_losses`,
  `team_margin_of_victory`, `team_strength_of_schedule`,
  `team_win_strength`, `team_pythagorean_win_strength`.
- Games-derived (2): `team_home_win_loss_ratio`,
  `team_away_win_loss_ratio`.

The two ratios are calculated from final games in the season's games files;
ties are excluded and a team without usable games data makes the season
invalid. Participant rows use the `team_name,number_of_victories` header and
labels 0 through 5.

The schema declares season years 2008–2026 and training years 2008–2025. As
with NFL, available training years are discovered from numeric data
subdirectories with the required files, without a fixed year cap. NBA
simulations use the shared model eligibility, training-fitted preprocessor,
class-index score aggregation, and ranking CSV output.
The schema's smoothing multiplicities for labels 0 through 5 are
`(1, 2, 4, 8, 14, 14)`.

## 3. Network definition and ML backend contract

### 3.1 Backend independence

Identifiers chosen at code-generation time (types, functions, parameters,
variables, fields, and persisted keys) MUST NOT collide with, shadow, or be
ambiguous with similarly named members of the selected backend or its
libraries, and MUST name what they actually hold. For example, a repository
method that persists a model MUST NOT be named like a backend method that
saves model weights, and a value scored on training data MUST NOT carry a name
that suggests evaluation data.

The domain layer MUST express models as a resolved network specification:

- positive input width;
- ordered positive hidden-layer widths;
- output width and class order from the registered sport/task schema (seven
  for NCAA basketball);
- hidden and output activation identifiers;
- loss identifier;
- optimizer identifier and numeric parameters;
- weight initialization identifier;
- L2 parameters;
- random seed;
- feature-schema and preprocessing identifiers.

Input and output dimensions MUST be obtained from the registered sport/task
module. Generic backend and training code MUST NOT hard-code NCAA's 64 inputs,
seven outputs, labels, or feature order.

The ML adapter MUST expose equivalent operations to:

1. build a model from the resolved specification;
2. train one epoch (or a precisely defined epoch equivalent) on training
   features/labels;
3. predict class scores/probabilities for a batch;
4. save and load a model artifact;
5. report backend identity/version and shape information.

The domain owns epoch scheduling, stopping rules, metrics, thresholds, model
eligibility, run status, and artifact metadata. The backend MUST NOT
silently redefine those semantics. A backend conformance suite MUST run
against every selected library.

An artifact is portable only to compatible runtime/backend versions; the
backend-independent part is its manifest and metadata, not necessarily its
weights. A model loader MUST reject unknown or incompatible backend formats
with a clear error.

### 3.2 Architecture layout

Network layouts are sequences of positive layer widths, input first and output
last, written as `x`-separated strings at the API boundary (for example
`64x48x24x7`). Implementations SHOULD store the resolved widths as an integer
array.

Request parameters:

- `networkStructureAlgorithm` is required. It MUST be one of `HOUR_GLASS`,
  `TAPERED_TREE`, `USER_DEFINED`, or `USER_DEFINED_RAND`. A missing or unknown
  value is rejected as a validation error (`400`); there is no default.
- `USER_DEFINED` and `USER_DEFINED_RAND` require `networkLayout`.
  `numberOfHiddenLayers` is ignored because the layout determines the hidden
  layer count.
- `HOUR_GLASS` and `TAPERED_TREE` require `numberOfHiddenLayers`, an integer
  `>= 3`; the API default is 11. `networkLayout` is ignored.
- Both generated shapes require the schema's input width `I` to be `>=` its
  output width `O`; otherwise the request is invalid.

Random choices MUST use the explicit run seed, so the same seed and inputs
always produce the same layout. The resolved full layout and the effective
hidden-layer count are persisted in the descriptor.

The layout resolver validates user-defined layouts with 1–256 hidden layers,
generated layouts with 3–256 hidden layers, positive widths, schema-matching
input/output widths, a maximum layer width of 100,000, and a maximum of
10,000,000 parameters.

**Notation.** `I` and `O` are the schema input and output widths, `H` is the
hidden-layer count, and `w[1..H]` are the hidden widths; the resolved layout is
`[I, w[1], ..., w[H], O]`. Layer 0 is the input layer (width `I`). Random
integers are drawn uniformly and inclusively from the stated range using the
seeded generator, in the order stated per algorithm. Linear interpolation
between layer `a` (width `x`) and layer `b` (width `y`) gives layer `j` the
width `x + floor((y - x) * (j - a) / (b - a))`, using mathematical floor.

- `P` (peak width) is a random integer in `[4*I, 10*I]`.
- `N` (neck width) is a random integer in `[2*O, 4*O]`.
- `F` (final hidden width) is a random integer in `[2*O, 4*O]`.

| Algorithm | Hidden-width generation |
|---|---|
| `HOUR_GLASS` | Two humps with a narrow neck between them. Draw `P`, then `N`, then `F`. For odd `H`, the neck is layer `n = (H+1)/2`, with peaks `p = n-1` and `q = n+1`. For even `H`, the neck is layers `H/2` and `H/2+1`, with peaks `p = H/2-1` and `q = H/2+2`. Set `w[p] = w[q] = P` and every neck layer to `N`. Layers `1..p-1` interpolate from layer 0 (`I`) to layer `p` (`P`). Layers `q+1..H` interpolate from layer `q` (`P`) to layer `H` (`F`). When `H` is 3 or 4, `q = H` and there are no smoothing layers: the shape is peak, neck, peak (and for `H = 4`, peak, neck, neck, peak). |
| `TAPERED_TREE` | One hump that rises quickly and tapers slowly. Draw `P`, then `F`. The peak is layer `p = ceil(H/4)`, with `w[p] = P`. Layers `1..p-1` interpolate from layer 0 (`I`) to layer `p` (`P`) (the rapid rise). Layers `p+1..H` interpolate from layer `p` (`P`) to layer `H` (`F`) (the gradual taper). |
| `USER_DEFINED` | Parse positive integers separated by `x`. The first and last widths MUST equal `I` and `O`. The hidden widths are the interior values, and `H` is their count (at least 1). The hidden widths are preserved. |
| `USER_DEFINED_RAND` | Resolve the layout as `USER_DEFINED`, then replace each hidden width in order with a seeded random integer in `[max(1, floor(previousWidth/2)), max(lowerBound+1, floor(currentWidth*3/2)))`, exclusive at the upper end. `previousWidth` is `I` for the first hidden layer and the preceding resolved hidden width thereafter. The user's widths act as upper guides; the layer count, `I`, and `O` never change. |

Worked examples with `I = 100`, `O = 3`, and drawn values `P = 700`, `N = 8`,
`F = 12` (hidden widths only):

| Algorithm | `H` | Hidden widths |
|---|---|---|
| `HOUR_GLASS` | 3 | 700, 8, 700 |
| `HOUR_GLASS` | 4 | 700, 8, 8, 700 |
| `HOUR_GLASS` | 7 | 300, 500, 700, 8, 700, 356, 12 |
| `HOUR_GLASS` | 20 | 166, 233, 300, 366, 433, 500, 566, 633, 700, 8, 8, 700, 614, 528, 442, 356, 270, 184, 98, 12 |
| `TAPERED_TREE` | 3 | 700, 356, 12 |
| `TAPERED_TREE` | 7 | 400, 700, 562, 424, 287, 149, 12 |
| `TAPERED_TREE` | 20 | 220, 340, 460, 580, 700, 654, 608, 562, 516, 470, 424, 378, 333, 287, 241, 195, 149, 103, 57, 12 |

### 3.3 Supported option identifiers

The input/config compatibility layer SHOULD recognize the identifiers
below. Mapping is an adapter responsibility. Unsupported or semantically
incompatible choices MUST be rejected or reported as an explicit
limitation; never map to an arbitrary default.

- **Hidden activations:** `ELU`, `GELU`, `HARDSIGMOID`, `HARDTANH`,
  `IDENTITY`, `LEAKYRELU`, `MISH`, `RELU`, `RELU6`, `SELU`, `SIGMOID`,
  `SOFTMAX`, `SOFTPLUS`, `SOFTSIGN`, `SWISH`, `TANH`.
- **Output activation:** `SOFTMAX` only.
- **Loss:** `SPARSE_MCXENT` only.
- **Optimizers:** `ADA_DELTA`, `ADA_GRAD`, `ADAM`, `ADA_MAX`, `AMS_GRAD`,
  `NADAM`, `RMS_PROP`, `SGD`.
- **Weight initialization:** `LECUN_NORMAL`, `LECUN_UNIFORM`, `NORMAL`,
  `ONES`, `RELU`, `RELU_UNIFORM`, `UNIFORM`, `XAVIER`, `XAVIER_UNIFORM`,
  `ZERO`.
- **Normalization:** `NORMALIZER_STANDARDIZE`,
  `NORMALIZER_ZERO_TO_ONE`, `NORMALIZER_NEGATIVE_ONE_TO_ONE`.

The output activation and loss are fixed by the classifier backend to softmax
and sparse categorical cross-entropy, respectively. Training labels are integer
class indexes. Hidden activation, optimizer, and initializer choices are
validated against the supported lists above.

### 3.4 Preprocessing and evaluation

Fit the selected feature normalizer on training features only. Persist all
parameters needed for transformation. Apply the same transform to training,
evaluation, tournament, and single-record inference. Do not normalize labels.
For a training column with mean `m`, population standard deviation `s`, minimum
`a`, and maximum `b`, use:

- `NORMALIZER_STANDARDIZE`: `(x - m) / s`;
- `NORMALIZER_ZERO_TO_ONE`: `(x - a) / (b - a)`;
- `NORMALIZER_NEGATIVE_ONE_TO_ONE`: `2 * (x - a) / (b - a) - 1`.

If a scale denominator is zero, transform that column to zero for every row
and persist the constant-column marker. Reject missing, NaN, and infinite
feature values; do not silently impute them. Values outside training min/max
are transformed by the same formula without clipping. A future clipping or
imputation policy requires a new preprocessing version.

Metrics are calculated from predicted classes and targets using the registered
module's fixed output-class order. For NCAA basketball that order is
`0, 1, 2, 3, 4, 5, 6`; generic metric code MUST support any valid class count.
Confusion-matrix rows are actual labels and columns are predicted labels. For
each class, calculate
precision=`TP/(TP+FP)`, recall=`TP/(TP+FN)`, and F1 as their harmonic mean;
when a denominator is zero, the corresponding value is zero. Overall
precision, recall, and F1 are unweighted macro averages over the registered
class order. The canonical metric record includes:

- overall accuracy;
- macro precision, recall, and F1;
- per-class confusion counts and a stable CSV representation;
- optional loss, epoch count, training error, and stopping reason.

`realNetworkAccuracy` is the arithmetic mean of accuracy, precision,
recall, and F1, on a 0–1 scale and remains a reported diagnostic. The
configured performance threshold is a percentage on a 0–100 scale; save when
evaluation `networkAccuracy * 100 >= threshold`. Keep the stopping criterion
and save-threshold score separate. The active metric definitions above are
implemented independently of Keras;
equivalent behavior is covered by unit tests.

**Training and evaluation are two distinct phases.** The active training
service operates as follows:

1. *Training phase.* Train one epoch at a time. At every
   `networkEvaluationIndex` epochs, score the network on the **training data**
   and compute the network error as `1 - recall` (macro recall on the training
   data). The dataset is materialized before epoch training, but evaluation
   features are not used for gradient updates or stopping. If the error is
   strictly below `maxNetworkError`, training stops
   early and the network is considered trained. Otherwise continue until
   `maxNumberOfTrainingEpochs`. Evaluation features may be loaded and
   validated before training starts, but are not predicted on or scored during
   this phase. This error is the descriptor's `trainingError`.
2. *Evaluation phase.* If and only if training stopped because
   `maxNetworkError` was reached, score the network once on the evaluation
   data and compute the canonical metrics. Evaluation accuracy is compared to
   the performance threshold to decide whether to persist.
3. If the epoch limit is exhausted without reaching `maxNetworkError`, the
   evaluation phase MUST NOT run. The network is discarded, no evaluation
   metrics exist, and the outcome is completed-below-target.

**Locked terminology.** Implementations MUST NOT conflate these terms in code,
logs, wire data, or docs. The data the network was not trained on is called the
*evaluation data* (never "held-out").

| Term | Definition | Data | Used for |
| --- | --- | --- | --- |
| training loss | The framework's per-epoch loss (for example cross-entropy), the quantity back-propagation minimizes. Not a rate and not comparable to `maxNetworkError`. | training | Diagnostics only |
| training error | `1 - macro recall` of predictions on the training data (`computeNetworkError`). 0 means every outcome category is right. | training | Early stop when strictly `< maxNetworkError` |
| training accuracy | Fraction of training rows predicted correctly. | training | Diagnostics |
| evaluation error/accuracy/precision/recall/F1 | Canonical metrics on the evaluation data; evaluation error is `1 - evaluation recall`. | evaluation | Persist when accuracy × 100 is `>= networkPerformanceThreshold` |
| composite percent | Mean of evaluation accuracy, precision, recall, F1, times 100. | evaluation | Diagnostic |

Rates are fractions in 0–1; loss and percentage fields are not. Very low
training error with high evaluation error means overfitting, which is addressed
by tuning (regularization, layer sizes, epoch counts, `maxNetworkError`), not by
a code change. Because error is sampled every `networkEvaluationIndex` epochs,
it can fall from above the target to far below it (even 0) between checks, so
the stop point may undershoot the target.

**Progress reporting.** The service emits DEBUG progress at reporting
milestones, error-check epochs, early stop, and the final epoch. The optional
`reportingInterval` request field controls milestone cadence; when omitted,
milestones are approximately every 10% of the epoch limit. A training summary
at INFO includes training metrics/confusion matrix and, when run, evaluation
metrics/confusion matrix and the persistence threshold. The service checks
training error on configured interval epochs and on the final epoch.

Evaluation years MUST be disjoint from training years. Tournament eligibility
rejects models trained on the requested year and also rejects evaluation-year
models by default. The tournament service's `allow_evaluation_years_for_prediction`
option defaults to false and is not exposed as an application setting.
Persisted manifests include year sets and the resolved feature/preprocessing
schema.

### 3.5 Training and persisted-model lifecycle

A single training request:

1. validate request fields and require disjoint, nonempty training/evaluation
   years;
2. allocate a unique model ID and record a process-local status run/correlation;
3. resolve the active sport/task configuration and architecture, derive input
   width and output classes from the module (64 inputs and seven outputs for
   NCAA basketball), and create train/evaluation matrices;
4. fit preprocessing on training features and persist its state;
5. build and train according to max epochs/evaluation interval/stopping
   criteria, scoring only the training data to decide when to stop and
   checking cancellation between epochs;
6. only if early stopping was reached, calculate evaluation-data metrics and
   record resolved parameters, seed, stopping reason, and runtime;
7. if early stopping is reached and the evaluation accuracy threshold is
   met, persist the model atomically and return its descriptor; otherwise
   record a distinct completed-below-target outcome, return the unsaved
   training report (no model), and discard the model state;
8. end the status run and release transient data.

The service distinguishes “completed but target not met” from “training
failed.” The single-training endpoint returns an unsaved training report for
completed-below-target (`networkSaved: false`, with training metrics and
evaluation metrics when evaluation ran). No persisted descriptor or model is
returned for this outcome. Models that do not qualify for persistence are not
retained after the training request.

Batch training MUST:

- accept a requested positive number of iterations and bounded total work;
- use a batch correlation ID and log each iteration number and outcome;
- generate/reuse dataset preparation only when the schema and preprocessing
  semantics match;
- create a fresh model ID/seed per iteration;
- check the kill switch/cancellation at least once each epoch and before a new
  iteration;
- count persisted models separately from completed/below-threshold/failed
  iterations;
- report failures explicitly and continue according to batch failure policy;
- expose lifecycle/progress in the process-local status endpoint.

The batch service captures the immutable training request when a batch is
accepted. Each iteration receives a fresh model ID and seed; a supplied seed
increments per iteration. Dataset preparation is reused within that batch
when the requested sport, years, and smoothing choice match.

The persisted-model evaluation service is shared internally, but the active
HTTP evaluation route is currently exposed under NCAABB only.

## 4. Tournament simulation behavior

All five registered sports use the shared ranking simulation service, which
returns team rankings rather than bracket output. The API accepts a tournament
year and automatically selects the sport's persisted networks. Available
tournament years are derived from directories with the required season-stat
files.

Before inference, the service parses and validates the selected season rows,
including feature width, finite numeric values, team identity, and uniqueness.
It sorts canonical team names and builds the team feature matrix once. Invalid
season data fails the simulation before scoring.

The service reads each requested model's JSON manifest before loading weights.
It filters missing, wrong-sport, malformed-year-metadata, or year-ineligible
networks and reports the eligible/dropped counts. Networks that fail loading or
prediction validation are skipped with a warning. The requested tournament
year cannot be one of the model's training
years, or evaluation years unless the service option to permit evaluation-year
prediction is enabled (default false). If no eligible models remain, the
simulation fails instead of returning an empty ranking.

For each team and each model that loads and returns valid predictions, the
service transforms the feature row with that model's persisted training-fitted
preprocessor and obtains one finite probability per output class. For a class
probability vector `p[0..C-1]`, its score is:

```text
score(team, model) = Σ for i=0..C-1: p[i] * (i + tournamentDistanceFactor)
```

`tournamentDistanceFactor` defaults to zero. Scores from all eligible models
are summed for each team. The service sorts and deduplicates model IDs before
processing; optional worker processes return per-model results for aggregation
in stable model-ID order. Every model used contributes to every team, and
changing network-list order does not change the ranking.

The response is a CSV with the header
`Rank,Team Name,Tournament Score,Average Tournament Score`. Teams are sorted
by descending aggregate score and canonical team name for ties. Scores are
formatted to four decimal places; the average column divides the total by the
number of models actually used. CSV quoting is applied to team names.

NFL may log a retrospective playoff comparison when `playoff_results.csv` is
available. This is diagnostic output and does not change the ranking response
or model scores.

## 5. Configuration and defaults

The backend loads deployment settings from environment variables with the
`SPORTSNEURD_` prefix (and `.env`), using validated defaults. Training options
are supplied per API request. The request DTO defaults and service-level
settings are:

| Setting | Default |
|---|---|
| `bind_host` | `127.0.0.1` |
| `port_start` / `port_end` | `8287` / `8400` |
| `resource_root` | `resources` |
| `cors_allowed_origins` | `["http://localhost:3000"]` |
| `performance_threshold` service fallback | `70` percent |
| `max_request_body_bytes` | 1,048,576 |
| `shutdown_deadline_seconds` | 30 |
| `batch_workers` / `simulation_workers` | 1 / 4 |
| `batch_queue_capacity` / `max_batch_iterations` | 10 / 10,000 |
| `tournament_distance_factor` | 0 |
| `smooth_training_data` / `smooth_evaluation_data` | false / true |
| `odds_schedule_sports` / `download_schedule_sports` | `["NBA", "NFL", "NCAABB"]` / `["NBA", "NFL", "NCAABB"]` |
| `process_manager` | false |
| `worker_idle_minutes` / `worker_lease_seconds` | 5 / 900 |
| training/access log levels | `INFO` / `INFO` |

The training API request defaults to 11 hidden layers, 1000 epochs,
`networkEvaluationIndex=1`, `maxNetworkError=0.02`,
`networkPerformanceThreshold=51`, standardization, ReLU hidden activation,
softmax output, sparse categorical cross-entropy, Adam, Xavier uniform
initialization, learning rate 0.001, L2 0.001, and no shuffling. The
`networkStructureAlgorithm` is required. The training/evaluation smoothing
fields default to the service settings above when omitted. Batch iteration
count is required.

The UI is separately configured through `NEXT_PUBLIC_SPORTSNEURD_*`
environment variables. Its defaults include API base URL `http://localhost`,
port range 8287–8400, port probe timeout 500 ms, poll interval 2000 ms, and
sport list `mlb,nfl,ncaabb,cfb,nba`. Optional season downloads and odds
downloads require `BALLDONTLIE_API_TOKEN` and `SPORTSNEURD_THEODDSAPI_KEY`,
respectively. Scheduled downloads are enabled only when the corresponding
credential is present.

## 6. Implementation map

Responsibilities map to these modules in `python-app/src/sportsneurd/`:

- Sport schemas/parsers: `sports/*/module.py`, `sports/*/csv_repository.py`.
- Domain types, feature preprocessing, metrics, and layouts: `domain/`.
- Sport registry and filesystem dataset/cache: `sports/registry.py`,
  `adapters/filesystem_resources.py`.
- Training, batch, evaluation, and ranking simulation:
  `application/training.py`, `application/batch.py`,
  `application/evaluation.py`, and `application/tournament.py`.
- Keras backend and model artifact storage: `adapters/keras_backend.py` and
  `adapters/model_repository.py`.
- FastAPI app composition and status: `main.py`, `status.py`, and `api/`.
- Next.js UI: `ui-app/app/`, `ui-app/components/`, and `ui-app/lib/`.

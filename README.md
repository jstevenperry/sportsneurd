# SportsNeurd

SportsNeurd is a sports network prediction system. It trains neural networks on
team season statistics and uses them to predict how far each team will go in a
tournament. It supports NCAA basketball (`ncaabb`), MLB (`mlb`), NFL (`nfl`),
college football (`cfb`), and NBA (`nba`).

The project has two parts:

- **`python-app/`**: the FastAPI backend that trains, saves, and evaluates
  networks, runs tournament simulations, and serves the HTTP API.
- **`ui-app/`**: a Next.js control app for predictions, network analytics,
  backend processes, training, simulations, and data downloads.

Other directories:

- `docs/`: design, domain, interface, storage, and testing specifications.
- `prompts/`: prompts used to generate the Python implementation.
- `sample_data/`: sample season, participant, and event data.

## Run the backend

Requires Python 3.12 and [`uv`](https://docs.astral.sh/uv/).

```sh
cd python-app
uv sync --frozen --extra dev
uv run sportsneurd
```

The server binds to the first free port in the range `8287`–`8400` on
`127.0.0.1` and logs the chosen port at startup. See
[`python-app/README.md`](python-app/README.md) for configuration and the
`SPORTSNEURD_` environment variables, including the optional managed-worker mode.

## Run the UI

```sh
cd ui-app
npm install
npm run dev
```

The UI runs on `http://localhost:3000`. Start at least one backend first so the
UI can find it.

## Checks

- Backend: `uv run pytest -m unit`, `uv run ruff check .`, `uv run mypy src`
  (run from `python-app/`; see the README for all test markers).
- UI: `npm run test`, `npm run lint`, `npm run build` (run from `ui-app/`).

## Documentation

Start with [`docs/design-spec.md`](docs/design-spec.md), which is the master
specification and links to the other specs in `docs/`.

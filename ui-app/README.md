# SportsNeurd Control UI

Next.js control app for SportsNeurd processes. It scans a port range, shows each SportsNeurd process and its runs, and starts runs. When a SportsNeurd process manager is available, the UI asks it for a worker for each run. Managed workers appear in PROCESSES; select one to see its live logs. An idle worker can also be stopped with **Shut down process**. The logs are available until the worker stops. Without a manager, the UI uses an idle manually started process. During a prediction simulation, the progress panel shows the process port.

Worker labels show their active run types, or **Idle** when no run is active. A worker's process view shows its PID. The log tail shows the latest 20 lines by default; choose another line count from the dropdown. Its height adjusts to the selected count, up to 50 lines. Expand **Full log** to see all retained output.

Select the manager to see process statistics for it and its workers. Cards show the PID, and worker cards also show the current activity. Statistics refresh every 2 seconds by default; the dropdown offers intervals of 2, 5, 10, 20, and 30 seconds. The CPU gauge uses 100% per logical core, like macOS Activity Monitor, over the latest sampling interval. Its scale extends to 300%; at or above that value, the gauge blinks and the readout still shows the actual usage. When reduced motion is enabled, the gauge has a red bezel instead of blinking. The memory gauge shows resident memory as a share of host physical memory. The gauges are beside a stack of thread count, resident memory, uptime, and separate disk read and write rates in MiB/s. Disk rates use the change in process counters between samples and show `—` until two samples are available or when counters are unavailable. Disk rates show activity, not how long a process waits for I/O. Child processes are not included.

Run the manager and its workers only on a trusted network. Their status, metrics, and log endpoints do not require authentication.

The ANALYTICS list shows, for the selected sport, the saved network counts from `GET /{sport}/networks/summary`. It uses the lowest SportsNeurd port found by the scan. It shows a message when no SportsNeurd process is running. It refreshes the summary after the interval chosen in the Refresh interval dropdown (10 to 120 seconds, default 90 seconds). A spinner in the heading shows when a request is in progress without blocking the page. The last summary stays available when you navigate away and return during the same page session; if it is due for refresh, it remains visible while the request runs. A failed refresh shows an error and keeps the last summary.

In PREDICTIONS, select a sport and run a simulation for the current schedule. The lookback defaults to seven days. The view shows recent final games and upcoming games with team odds, network scores, and predicted winners. A run and its results remain available when switching views within the current page session.

Recent games mark incorrect picks. When game odds are available, **BOOK WRONG** marks games where both SportsNeurd and the bookmaker picked incorrectly, and **NEURD ALERT** marks correctly predicted upsets. Upcoming games mark predicted upsets and road wins. **Download Results** creates WordPress block HTML with the game flags and bookmaker links when available.

## Configuration

Set these environment variables (for example in `.env.local`). All are optional.

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_SPORTSNEURD_BASE_URL` | `http://localhost` | Scheme and host only; the port is appended per process. |
| `NEXT_PUBLIC_SPORTSNEURD_PORT_START` | `8287` | First port in the scan range (inclusive). |
| `NEXT_PUBLIC_SPORTSNEURD_PORT_END` | `8400` | Last port in the scan range (inclusive). |
| `NEXT_PUBLIC_SPORTSNEURD_POLL_INTERVAL_MS` | `2000` | Delay between scans. |
| `NEXT_PUBLIC_SPORTSNEURD_PORT_TIMEOUT_MS` | `500` | Per-port timeout for the `/status` probe. |
| `NEXT_PUBLIC_SPORTSNEURD_SPORTS` | `mlb,nfl,ncaabb,cfb,nba` | Comma-separated sports offered in PREDICTIONS, ANALYTICS, and the run form. |

The app runs on `http://localhost:3000`, which the backend allows by default.

## Scripts

- `npm run dev` starts the dev server.
- `npm run test` runs the Vitest suite once.
- `npm run lint` runs ESLint.
- `npm run build` builds the app.


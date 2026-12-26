import { useEffect, useState } from "react";
import { RankingTable } from "@/components/RankingTable";
import { cancelRun } from "@/lib/cancel-client";
import { dismissRun } from "@/lib/dismiss-client";
import { formatDuration } from "@/lib/format-duration";
import {
  downloadEtaSeconds,
  fetchDownloadJob,
  type DownloadJobDetails,
} from "@/lib/download-client";
import { startRun, type RunResult } from "@/lib/run-client";
import type { FetchLike, RunStatus } from "@/lib/types";

const DOWNLOAD_POLL_MILLIS = 2000;

interface RunTableProps {
  runs: RunStatus[];
  baseUrl?: string;
  port?: number;
  fetchImpl?: FetchLike;
}

function formatElapsed(run: RunStatus, now: number): string {
  const end = run.state === "RUNNING" ? now : run.endedAtMillis;
  if (typeof run.startedAtMillis !== "number" || typeof end !== "number") {
    return "—";
  }
  return formatDuration(Math.floor((end - run.startedAtMillis) / 1000));
}

function formatMetadataValue(value: unknown): string {
  if (typeof value === "object" && value !== null) {
    return JSON.stringify(value);
  }
  return String(value);
}

export function RunTable({ runs, baseUrl, port, fetchImpl }: RunTableProps) {
  const [now, setNow] = useState(() => Date.now());
  const busy = runs.some((run) => run.state === "RUNNING");

  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [busy]);

  if (runs.length === 0) {
    return <p>No runs on this process.</p>;
  }
  const newestFirst = [...runs].sort(
    (a, b) => (b.startedAtMillis ?? 0) - (a.startedAtMillis ?? 0),
  );
  return (
    <div className="run-list">
      {newestFirst.map((run, index) => (
        <div key={`${run.correlationId ?? "run"}-${index}`} className="run-block">
        <dl className="run">
          <div className="run-group">
            <div>
              <dt>Run type</dt>
              <dd>{run.runType ?? "—"}</dd>
            </div>
            <div>
              <dt>State</dt>
              <dd>
                <span className={`badge badge-${run.state.toLowerCase()}`}>
                  {run.state}
                </span>
              </dd>
            </div>
            <div>
              <dt>Sport</dt>
              <dd>{run.sport ?? "—"}</dd>
            </div>
            {run.runType !== "ODDS_DOWNLOAD" && (
              <div>
                <dt>Activity</dt>
                <dd>{run.activity ?? "—"}</dd>
              </div>
            )}
          </div>
          <div>
            <dt>Correlation ID</dt>
            <dd className="id-cell">{run.correlationId ?? "—"}</dd>
          </div>
          <div>
            <dt>Progress</dt>
            <dd>
              {run.progress ? (
                <>
                  <progress
                    value={run.progress.percent}
                    max={100}
                    role="progressbar"
                    aria-valuenow={run.progress.percent}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-label="Run progress"
                  />{" "}
                  {run.progress.current} / {run.progress.total}
                </>
              ) : (
                "N/A"
              )}
              {(run.runType === "BATCH_TRAINING" || run.runType === "SIMULATION") &&
                run.state === "RUNNING" && (
                <>
                  {" "}
                  (
                  {typeof run.estimatedRemainingSeconds !== "number"
                    ? "Calculating…"
                    : `${formatDuration(run.estimatedRemainingSeconds)} remaining`}
                  )
                </>
              )}
              {run.runType === "DOWNLOAD" && run.state === "RUNNING" && (
                <>
                  {" "}
                  (<DownloadEta progress={run.progress} sport={run.sport} now={now} />)
                </>
              )}
            </dd>
          </div>
          <div className="run-group">
            <div>
              <dt>Elapsed time</dt>
              <dd>{formatElapsed(run, now)}</dd>
            </div>
            {run.savedNetworks !== null && (
              <div>
                <dt>Saved networks</dt>
                <dd>{run.savedNetworks}</dd>
              </div>
            )}
            {run.outcome && (
              <div>
                <dt>Outcome</dt>
                <dd>
                  <span className={`badge badge-${run.outcome.toLowerCase()}`}>
                    {run.outcome}
                  </span>
                </dd>
              </div>
            )}
          </div>
          {run.endedAtMillis !== null && run.endedAtMillis !== undefined && (
            <div>
              <dt>Completed at</dt>
              <dd>{new Date(run.endedAtMillis).toLocaleString()}</dd>
            </div>
          )}
          {run.runType === "BATCH_TRAINING" &&
            run.requestBody !== null &&
            run.sport !== null &&
            port !== undefined &&
            baseUrl !== undefined && (
              <RunAgainButton
                baseUrl={baseUrl}
                port={port}
                sport={run.sport}
                body={run.requestBody}
                disabled={busy}
                fetchImpl={fetchImpl}
              />
            )}
        </dl>
          {run.requestBody !== null && (
            <details className="run-metadata" open>
              <summary>Request metadata</summary>
              <dl className="metadata-grid" aria-label="Request metadata">
                {Object.entries(run.requestBody).map(([key, value]) => (
                  <div key={key} className="metadata-chip">
                    <dt>{key}</dt>
                    <dd>
                      {formatMetadataValue(value)}
                    </dd>
                  </div>
                ))}
              </dl>
            </details>
          )}
          {run.dataLocations !== undefined && run.dataLocations.length > 0 && (
            <details className="run-metadata" open>
              <summary>Data locations</summary>
              <ul className="data-locations" aria-label="Data locations">
                {run.dataLocations.map((location) => (
                  <li key={location}>
                    <code>{location}</code>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {run.runType === "DOWNLOAD" &&
            run.correlationId !== null &&
            port !== undefined &&
            baseUrl !== undefined && (
            <DownloadMessages
              baseUrl={baseUrl}
              port={port}
              jobId={run.correlationId}
              running={run.state === "RUNNING"}
              finalMessage={run.state === "RUNNING" ? null : run.result}
              fetchImpl={fetchImpl}
            />
          )}
          {run.state !== "RUNNING" &&
            run.correlationId !== null &&
            port !== undefined &&
            baseUrl !== undefined && (
              <DismissButton
                baseUrl={baseUrl}
                port={port}
                correlationId={run.correlationId}
                fetchImpl={fetchImpl}
              />
            )}
          {run.correlationId !== null &&
            port !== undefined &&
            baseUrl !== undefined && (
              <CancelButton
                baseUrl={baseUrl}
                port={port}
                correlationId={run.correlationId}
                enabled={
                  run.state === "RUNNING" &&
                  (run.runType === "BATCH_TRAINING" ||
                    run.runType === "SIMULATION" ||
                    run.runType === "DOWNLOAD")
                }
                fetchImpl={fetchImpl}
              />
            )}
          {run.runType === "ODDS_DOWNLOAD" && run.result && (
            <details className="run-messages">
              <summary>Messages</summary>
              <div className="run-messages-body" aria-label="Odds messages">
                <p>{run.result}</p>
              </div>
            </details>
          )}
          {run.runType === "SIMULATION" &&
            run.state !== "RUNNING" &&
            run.result &&
            run.outcome === "COMPLETED" &&
            run.sport !== null && (
              <RankingTable
                text={run.result}
                sport={run.sport}
                tournamentYear={run.requestBody?.tournamentYear}
              />
            )}
        </div>
      ))}
    </div>
  );
}

interface DismissButtonProps {
  baseUrl: string;
  port: number;
  correlationId: string;
  fetchImpl?: FetchLike;
}

function DismissButton({ baseUrl, port, correlationId, fetchImpl }: DismissButtonProps) {
  const [message, setMessage] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onClick() {
    setPending(true);
    const outcome = await dismissRun(baseUrl, port, correlationId, fetchImpl);
    setMessage(outcome.ok ? null : outcome.message);
    setPending(false);
  }

  return (
    <>
      <button
        type="button"
        className="dismiss-icon"
        onClick={onClick}
        disabled={pending}
        title="Dismiss this run"
        aria-label="Dismiss this run"
      >
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6" />
        </svg>
      </button>
      {message && <p role="alert">{message}</p>}
    </>
  );
}


interface DownloadEtaProps {
  progress: { current: number; total: number } | null;
  sport: string | null;
  now: number;
}

// Counts down from the last progress change. Remaining work is
// (total - current) requests at the sport's throttle interval.
function DownloadEta({ progress, sport, now }: DownloadEtaProps) {
  const current = progress?.current ?? 0;
  const total = progress?.total ?? 0;
  const [anchor, setAnchor] = useState({ current, total, at: now });
  if (anchor.current !== current || anchor.total !== total) {
    setAnchor({ current, total, at: now });
  }

  if (!progress || progress.total <= 0) return <>Calculating…</>;
  const elapsed = Math.max(0, Math.floor((now - anchor.at) / 1000));
  const remaining =
    downloadEtaSeconds(progress.current, progress.total, sport) - elapsed;
  return <>{formatDuration(remaining)} remaining</>;
}

interface DownloadMessagesProps {
  baseUrl: string;
  port: number;
  jobId: string;
  running: boolean;
  finalMessage: string | null;
  fetchImpl?: FetchLike;
}

function DownloadMessages({
  baseUrl,
  port,
  jobId,
  running,
  finalMessage,
  fetchImpl,
}: DownloadMessagesProps) {
  const [job, setJob] = useState<DownloadJobDetails | null>(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      fetchDownloadJob(baseUrl, port, jobId, fetchImpl).then((details) => {
        if (active && details) setJob(details);
      });
    };
    load();
    if (!running) {
      return () => {
        active = false;
      };
    }
    const timer = setInterval(load, DOWNLOAD_POLL_MILLIS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [baseUrl, port, jobId, running, fetchImpl]);

  return (
    <details className="run-messages">
      <summary>Messages</summary>
      <div className="run-messages-body" aria-label="Download messages">
        {job?.lastError && <p role="alert">Error: {job.lastError}</p>}
        {job?.failedTeams.map((entry) => (
          <p key={`${entry.season}-${entry.abbreviation}`}>
            Failed {entry.abbreviation} ({entry.season}): {entry.error}
          </p>
        ))}
        {finalMessage && <p>{finalMessage}</p>}
        {!job?.lastError && (job?.failedTeams.length ?? 0) === 0 && !finalMessage && (
          <p>No messages.</p>
        )}
      </div>
    </details>
  );
}

interface CancelButtonProps {
  baseUrl: string;
  port: number;
  correlationId: string;
  enabled: boolean;
  fetchImpl?: FetchLike;
}

function CancelButton({
  baseUrl,
  port,
  correlationId,
  enabled,
  fetchImpl,
}: CancelButtonProps) {
  const [message, setMessage] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onClick() {
    setPending(true);
    const outcome = await cancelRun(baseUrl, port, correlationId, fetchImpl);
    setMessage(outcome.ok ? null : outcome.message);
    setPending(false);
  }

  return (
    <>
      <button
        type="button"
        className="cancel-icon"
        onClick={onClick}
        disabled={!enabled || pending}
        title="Cancel current run"
        aria-label="Cancel current run"
      >
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <rect x="6" y="6" width="12" height="12" rx="1" />
        </svg>
      </button>
      {message && <p role="alert">{message}</p>}
    </>
  );
}

interface RunAgainButtonProps {
  baseUrl: string;
  port: number;
  sport: string;
  body: Record<string, unknown>;
  disabled: boolean;
  fetchImpl?: FetchLike;
}

function RunAgainButton({
  baseUrl,
  port,
  sport,
  body,
  disabled,
  fetchImpl,
}: RunAgainButtonProps) {
  const [result, setResult] = useState<RunResult | null>(null);
  const [pending, setPending] = useState(false);

  async function onClick() {
    setPending(true);
    const outcome = await startRun({
      baseUrl,
      port,
      sport,
      runType: "BATCH_TRAINING",
      body,
      fetchImpl,
    });
    setResult(outcome);
    setPending(false);
  }

  return (
    <div className="run-again">
      <button type="button" className="lcars-button" onClick={onClick} disabled={disabled || pending}>
        Run again
      </button>
      {result?.ok && <p>Batch started (HTTP {result.status}).</p>}
      {result && !result.ok && <p role="alert">{result.message}</p>}
    </div>
  );
}

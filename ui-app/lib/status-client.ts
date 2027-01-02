import type { FetchLike, Responder, RunType, StatusResponse } from "@/lib/types";

export const defaultFetch: FetchLike = (input, init) => fetch(input, init);

const runDescriptions: Record<RunType, string> = {
  SINGLE_TRAINING: "Training",
  BATCH_TRAINING: "Training",
  SIMULATION: "Simulation",
  DOWNLOAD: "Data download",
  ODDS_DOWNLOAD: "Odds download",
  PREDICTIONS_SNAPSHOT: "Predictions snapshot",
};

export function workerDescription(status: StatusResponse): string {
  const active = status.runs
    .filter((run) => run.state === "RUNNING")
    .map((run) => {
      const description = run.runType ? runDescriptions[run.runType] : "Working";
      return run.sport ? `${run.sport.toUpperCase()} ${description}` : description;
    });
  return active.length ? [...new Set(active)].join(" / ") : "Idle";
}

// Formats a start time as local MM/DD/YYYY HH:MM.
export function formatStartedAt(millis: number): string {
  const date = new Date(millis);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}/${pad(date.getDate())}/${date.getFullYear()} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function isStatusResponse(value: unknown): value is StatusResponse {
  return (
    typeof value === "object" &&
    value !== null &&
    "port" in value &&
    "runs" in value &&
    Array.isArray(value.runs)
  );
}

export async function probePort(
  baseUrl: string,
  port: number,
  timeoutMs: number,
  fetchImpl: FetchLike = defaultFetch,
): Promise<Responder | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    let response: Response;
    try {
      response = await fetchImpl(`${baseUrl}:${port}/status`, {
        method: "GET",
        signal: controller.signal,
      });
    } catch {
      return null;
    }

    const body: unknown = await response.json().catch(() => null);
    if (response.ok && isStatusResponse(body)) {
      return { kind: "sportsneurd", port, status: body };
    }
    return { kind: "unknown", port };
  } finally {
    clearTimeout(timer);
  }
}

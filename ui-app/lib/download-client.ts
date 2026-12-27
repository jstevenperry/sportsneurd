import type { FetchLike } from "@/lib/types";

export const ALL_SEASONS = "ALL";
export const FIRST_DOWNLOAD_YEAR = 2000;
// Must match the defaults in python-app/src/sportsneurd/adapters/balldontlie.py.
export const DOWNLOAD_REQUEST_INTERVAL_SECONDS = 15;
export const NCAABB_REQUEST_INTERVAL_SECONDS = 1;

export function downloadIntervalSeconds(sport?: string | null): number {
  return sport?.toUpperCase() === "NCAABB"
    ? NCAABB_REQUEST_INTERVAL_SECONDS
    : DOWNLOAD_REQUEST_INTERVAL_SECONDS;
}

export function downloadEtaSeconds(
  current: number,
  total: number,
  sport?: string | null,
): number {
  // The in-flight request counts as one interval, so the counter does not reach 0 before the last request ends.
  return (Math.max(0, total - current) + 1) * downloadIntervalSeconds(sport);
}

export interface DownloadFailedTeam {
  season: number;
  abbreviation: string;
  error: string;
}

export interface DownloadJobDetails {
  jobId: string;
  state: string;
  filesWritten: number;
  failedRequests: number;
  failedTeams: DownloadFailedTeam[];
  lastError: string | null;
  elapsedSeconds: number;
}

export type DownloadStartResult =
  | { ok: true; jobId: string }
  | { ok: false; message: string };

export function downloadYearOptions(currentYear: number): number[] {
  const years: number[] = [];
  for (let year = currentYear; year >= FIRST_DOWNLOAD_YEAR; year -= 1) {
    years.push(year);
  }
  return years;
}

export function seasonParam(selected: string[]): string {
  if (selected.includes(ALL_SEASONS)) return ALL_SEASONS;
  return [...selected].sort((a, b) => Number(a) - Number(b)).join(",");
}

export async function startDownload(
  baseUrl: string,
  port: number,
  sport: string,
  seasons: string[],
  fetchImpl: FetchLike = fetch,
  leaseId?: string,
): Promise<DownloadStartResult> {
  const params = new URLSearchParams({
    sport,
    season: seasonParam(seasons),
  });
  let response: Response;
  try {
    response = await fetchImpl(`${baseUrl}:${port}/admin/downloads?${params}`, {
      method: "POST",
      ...(leaseId ? { headers: { "X-Worker-Lease": leaseId } } : {}),
    });
  } catch {
    return { ok: false, message: `Could not reach SportsNeurd on port ${port}.` };
  }
  const body: unknown = await response.json().catch(() => null);
  if (response.status === 202 && isRecord(body) && typeof body.jobId === "string") {
    return { ok: true, jobId: body.jobId };
  }
  const message =
    isRecord(body) && typeof body.message === "string"
      ? body.message
      : isRecord(body) && typeof body.detail === "string"
        ? body.detail
      : `Download failed with status ${response.status}.`;
  return { ok: false, message };
}

export type OddsDownloadResult =
  | { ok: true; outcome: string; message: string }
  | { ok: false; message: string };

export async function startOddsDownload(
  baseUrl: string,
  port: number,
  sport: string,
  fetchImpl: FetchLike = fetch,
  leaseId?: string,
): Promise<OddsDownloadResult> {
  const params = new URLSearchParams({ sport });
  let response: Response;
  try {
    response = await fetchImpl(`${baseUrl}:${port}/admin/odds/downloads?${params}`, {
      method: "POST",
      ...(leaseId ? { headers: { "X-Worker-Lease": leaseId } } : {}),
    });
  } catch {
    return { ok: false, message: `Could not reach SportsNeurd on port ${port}.` };
  }
  const body: unknown = await response.json().catch(() => null);
  if (response.ok && isRecord(body) && typeof body.message === "string") {
    return {
      ok: true,
      outcome: typeof body.outcome === "string" ? body.outcome : "",
      message: body.message,
    };
  }
  const message =
    isRecord(body) && typeof body.message === "string"
      ? body.message
      : isRecord(body) && typeof body.detail === "string"
        ? body.detail
      : `Odds download failed with status ${response.status}.`;
  return { ok: false, message };
}

export async function fetchDownloadJob(
  baseUrl: string,
  port: number,
  jobId: string,
  fetchImpl: FetchLike = fetch,
): Promise<DownloadJobDetails | null> {
  try {
    const response = await fetchImpl(
      `${baseUrl}:${port}/admin/downloads/${encodeURIComponent(jobId)}`,
      { method: "GET" },
    );
    if (!response.ok) return null;
    const body: unknown = await response.json();
    return isRecord(body) ? toDetails(body) : null;
  } catch {
    return null;
  }
}

function toDetails(body: Record<string, unknown>): DownloadJobDetails {
  const failed = Array.isArray(body.failedTeams) ? body.failedTeams : [];
  return {
    jobId: String(body.jobId ?? ""),
    state: String(body.state ?? ""),
    filesWritten: Number(body.filesWritten ?? 0),
    failedRequests: Number(body.failedRequests ?? 0),
    failedTeams: failed
      .filter(isRecord)
      .map((entry) => ({
        season: Number(entry.season ?? 0),
        abbreviation: String(entry.abbreviation ?? ""),
        error: String(entry.error ?? ""),
      })),
    lastError: typeof body.lastError === "string" ? body.lastError : null,
    elapsedSeconds: Number(body.elapsedSeconds ?? 0),
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

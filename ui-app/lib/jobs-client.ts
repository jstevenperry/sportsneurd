import { request } from "@/lib/settings-client";
import type { FetchLike } from "@/lib/types";

export type JobOutcome = "completed" | "failed" | "not_completed";

export interface JobRunRow {
  startedAt: string;
  finishedAt: string;
  durationSeconds: number;
  outcome: JobOutcome;
  error: string | null;
}

export interface AutomaticJob {
  name: string;
  times: string[];
  nextRunAt: string;
  runningSince: string | null;
  runs: JobRunRow[];
}

interface JobsRequest {
  baseUrl: string;
  port: number;
  fetchImpl?: FetchLike;
}

export async function fetchJobs({
  baseUrl,
  port,
  fetchImpl = fetch,
}: JobsRequest): Promise<AutomaticJob[]> {
  const body = await request(fetchImpl, `${baseUrl}:${port}/admin/jobs`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  return (body as { jobs: AutomaticJob[] }).jobs;
}

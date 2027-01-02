"use client";

import { useEffect, useState } from "react";
import { fetchJobs, type AutomaticJob, type JobOutcome } from "@/lib/jobs-client";
import type { FetchLike } from "@/lib/types";

const REFRESH_INTERVAL_MS = 30000;

const OUTCOME_LABELS: Record<JobOutcome, string> = {
  completed: "Completed",
  failed: "Failed",
  not_completed: "Not completed",
};

interface AutomaticJobsViewProps {
  baseUrl: string;
  port: number | null;
  fetchImpl?: FetchLike;
}

export function AutomaticJobsView({ baseUrl, port, fetchImpl }: AutomaticJobsViewProps) {
  const [jobs, setJobs] = useState<AutomaticJob[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (port === null) return;
    let active = true;
    const load = () =>
      fetchJobs({ baseUrl, port, fetchImpl })
        .then((list) => {
          if (!active) return;
          setJobs(list);
          setError(null);
        })
        .catch((reason: unknown) => {
          if (!active) return;
          setError(reason instanceof Error ? reason.message : "Could not load jobs.");
        });
    void load();
    const timer = setInterval(() => void load(), REFRESH_INTERVAL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [baseUrl, port, fetchImpl]);

  if (port === null) {
    return <p>No SportsNeurd manager found.</p>;
  }

  return (
    <section className="automatic-jobs">
      <h2>Automatic Jobs</h2>
      {error && <p role="alert">{error}</p>}
      {jobs === null && !error && <p>Loading jobs...</p>}
      {jobs?.map((job) => (
        <article key={job.name} className="job-card">
          <h3>{job.name}</h3>
          <dl>
            <dt>Scheduled</dt>
            <dd>{job.times.join(", ")}</dd>
            <dt>Next run</dt>
            <dd>{formatDateTime(job.nextRunAt)}</dd>
            {job.runningSince && (
              <>
                <dt>Running since</dt>
                <dd>{formatDateTime(job.runningSince)}</dd>
              </>
            )}
          </dl>
          {job.runs.length === 0 ? (
            <p>No runs recorded yet.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Started</th>
                  <th>Duration</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {job.runs.map((run) => (
                  <tr key={run.startedAt}>
                    <td>{formatDateTime(run.startedAt)}</td>
                    <td>{formatDuration(run.durationSeconds)}</td>
                    <td title={run.error ?? undefined}>{OUTCOME_LABELS[run.outcome]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </article>
      ))}
    </section>
  );
}

function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString();
}

function formatDuration(totalSeconds: number): string {
  const seconds = Math.round(totalSeconds);
  const minutes = Math.floor(seconds / 60);
  const hours = Math.floor(minutes / 60);
  if (hours > 0) return `${hours}h ${minutes % 60}m`;
  if (minutes > 0) return `${minutes}m ${seconds % 60}s`;
  return `${seconds}s`;
}

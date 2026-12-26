import { probePort } from "@/lib/status-client";
import type { FetchLike, Responder } from "@/lib/types";

export interface ScanOptions {
  baseUrl: string;
  portStart: number;
  portEnd: number;
  timeoutMs: number;
  fetchImpl?: FetchLike;
}

export async function scanPorts({
  baseUrl,
  portStart,
  portEnd,
  timeoutMs,
  fetchImpl,
}: ScanOptions): Promise<Responder[]> {
  const ports = Array.from(
    { length: portEnd - portStart + 1 },
    (_, index) => portStart + index,
  );
  const results = await Promise.all(
    ports.map((port) => probePort(baseUrl, port, timeoutMs, fetchImpl)),
  );
  return results.filter((result): result is Responder => result !== null);
}

/**
 * Returns the lowest SportsNeurd port with no running run and not in `reserved`, or null when none is free.
 * The chosen port is added to `reserved` before this function returns, so a concurrent caller cannot pick it.
 */
export async function findFreeSportsneurdPort(
  options: ScanOptions,
  reserved: Set<number> = new Set(),
): Promise<number | null> {
  const responders = await scanPorts(options);
  const free = responders.find(
    (responder) =>
      responder.kind === "sportsneurd" &&
      responder.status.role !== "manager" &&
      !reserved.has(responder.port) &&
      responder.status.runs.every((run) => run.state !== "RUNNING"),
  );
  if (!free) return null;
  reserved.add(free.port);
  return free.port;
}

export interface PollingOptions {
  scan: () => Promise<Responder[]>;
  intervalMs: number;
  onResults: (results: Responder[]) => void;
}

/** Returns a stop function. The next scan is scheduled only after the current one finishes. */
export function startPolling({
  scan,
  intervalMs,
  onResults,
}: PollingOptions): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const tick = async () => {
    const startedAt = Date.now();
    const results = await scan();
    if (stopped) {
      return;
    }
    onResults(results);
    const elapsed = Date.now() - startedAt;
    timer = setTimeout(tick, Math.max(0, intervalMs - elapsed));
  };

  void tick();

  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}

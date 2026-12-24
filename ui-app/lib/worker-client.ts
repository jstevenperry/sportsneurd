import type { FetchLike, Responder } from "@/lib/types";

export interface WorkerLease {
  port: number;
  leaseId?: string;
  renew: () => Promise<void>;
  release: () => Promise<void>;
}

async function errorMessage(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => null);
  if (typeof body === "object" && body !== null) {
    if ("message" in body && typeof body.message === "string") return body.message;
    if ("detail" in body && typeof body.detail === "string") return body.detail;
  }
  return `Worker manager request failed with status ${response.status}.`;
}

export async function acquireWorker(
  baseUrl: string,
  responders: Responder[],
  reserved: Set<number>,
  fetchImpl: FetchLike = fetch,
): Promise<WorkerLease | null> {
  const manager = responders.find(
    (item) => item.kind === "sportsneurd" && item.status.role === "manager",
  );
  if (manager) {
    const url = `${baseUrl}:${manager.port}/manager/workers`;
    const response = await fetchImpl(`${url}/acquire`, { method: "POST" });
    if (!response.ok) throw new Error(await errorMessage(response));
    const body: unknown = await response.json();
    if (
      typeof body !== "object" || body === null ||
      !("port" in body) || typeof body.port !== "number" ||
      !("leaseId" in body) || typeof body.leaseId !== "string"
    ) {
      throw new Error("Worker manager returned an invalid lease.");
    }
    const { port, leaseId } = body;
    const leaseAction = async (action: "renew" | "release") => {
      const result = await fetchImpl(`${url}/${port}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ leaseId }),
      });
      if (!result.ok) throw new Error(await errorMessage(result));
    };
    return {
      port,
      leaseId,
      renew: () => leaseAction("renew"),
      release: () => leaseAction("release"),
    };
  }

  const free = responders
    .filter((item) =>
      item.kind === "sportsneurd" &&
      item.status.role !== "manager" && item.status.role !== "worker" &&
      !reserved.has(item.port) &&
      item.status.runs.every((run) => run.state !== "RUNNING"),
    )
    .sort((a, b) => a.port - b.port)[0];
  if (!free) return null;
  reserved.add(free.port);
  return {
    port: free.port,
    renew: async () => {},
    release: async () => { reserved.delete(free.port); },
  };
}

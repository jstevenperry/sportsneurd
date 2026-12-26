import type { Responder } from "@/lib/types";

export function findIdlePort(responders: Responder[]): number | null {
  const idle = responders
    .filter(
      (responder) =>
        responder.kind === "sportsneurd" &&
        responder.status.role !== "manager" && responder.status.role !== "worker" &&
        !responder.status.runs.some((run) => run.state === "RUNNING"),
    )
    .map((responder) => responder.port);
  return idle.length > 0 ? Math.min(...idle) : null;
}

import type { Responder, RunType, StatusResponse } from "@/lib/types";

interface ProcessListProps {
  responders: Responder[];
  selectedPort: number | null;
  onSelect: (port: number) => void;
}

const runDescriptions: Record<RunType, string> = {
  SINGLE_TRAINING: "Training",
  BATCH_TRAINING: "Training",
  SIMULATION: "Simulation",
  DOWNLOAD: "Data download",
  ODDS_DOWNLOAD: "Odds download",
};

function workerDescription(status: StatusResponse): string {
  const active = status.runs
    .filter((run) => run.state === "RUNNING")
    .map((run) => {
      const description = run.runType ? runDescriptions[run.runType] : "Working";
      return run.sport ? `${run.sport.toUpperCase()} ${description}` : description;
    });
  return active.length ? [...new Set(active)].join(" / ") : "Idle";
}

export function ProcessList({
  responders,
  selectedPort,
  onSelect,
}: ProcessListProps) {
  if (responders.length === 0) {
    return <p>No responders found in the port range.</p>;
  }
  return (
    <ul>
      {responders.map((responder) => {
        const label =
          responder.kind === "sportsneurd"
            ? responder.status.role === "worker"
              ? `Port ${responder.port} · worker · ${workerDescription(responder.status)}`
              : `Port ${responder.port} · SportsNeurd${responder.status.role ? ` ${responder.status.role}` : ""}`
            : `Port ${responder.port} · unknown`;
        return (
          <li key={responder.port}>
            <button
              type="button"
              aria-pressed={selectedPort === responder.port}
              onClick={() => onSelect(responder.port)}
            >
              {label}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

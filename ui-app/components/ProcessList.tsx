import { workerDescription } from "@/lib/status-client";
import type { Responder } from "@/lib/types";

interface ProcessListProps {
  responders: Responder[];
  selectedPort: number | null;
  onSelect: (port: number) => void;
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

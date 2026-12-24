import { describe, expect, it } from "vitest";
import { findIdlePort } from "@/lib/idle-port";
import type { Responder, RunStatus } from "@/lib/types";

const run = (state: RunStatus["state"]): RunStatus =>
  ({ state } as unknown as RunStatus);

const sportsneurd = (port: number, states: RunStatus["state"][]): Responder =>
  ({
    kind: "sportsneurd",
    port,
    status: { runs: states.map(run) },
  }) as unknown as Responder;

describe("findIdlePort", () => {
  it("does not select the manager as an idle worker", () => {
    const manager: Responder = {
      kind: "sportsneurd", port: 8287,
      status: { port: 8287, startedAtMillis: 0, runs: [], role: "manager" },
    };
    expect(findIdlePort([manager])).toBeNull();
  });

  it("does not select a managed worker without a lease", () => {
    const worker: Responder = {
      kind: "sportsneurd", port: 8288,
      status: { port: 8288, startedAtMillis: 0, runs: [], role: "worker" },
    };
    expect(findIdlePort([worker])).toBeNull();
  });

  it("returns the lowest port of a SportsNeurd process with no running run", () => {
    const responders: Responder[] = [
      sportsneurd(8290, ["IDLE"]),
      sportsneurd(8288, ["RUNNING"]),
      sportsneurd(8289, []),
    ];
    expect(findIdlePort(responders)).toBe(8289);
  });

  it("ignores unknown responders", () => {
    const responders: Responder[] = [{ kind: "unknown", port: 8285 }];
    expect(findIdlePort(responders)).toBeNull();
  });

  it("returns null when every SportsNeurd process is busy", () => {
    const responders: Responder[] = [sportsneurd(8287, ["RUNNING"])];
    expect(findIdlePort(responders)).toBeNull();
  });
});

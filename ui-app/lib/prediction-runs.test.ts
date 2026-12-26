import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  clearPredictionRuns,
  getRunState,
  runPrediction,
  type PredictionApi,
} from "@/lib/prediction-runs";
import type { PredictionSchedule } from "@/lib/predictions";
import type { ParsedRanking } from "@/lib/ranking-table";

const schedule: PredictionSchedule = {
  tournamentYear: 2026,
  today: "2026-10-28",
  lookbackDays: 7,
  windowStart: "2026-10-21",
  dataDate: "2026-10-20",
  bdlDataDate: "2026-10-20",
  oddsDataDate: null,
  recent: [],
  upcoming: [],
};

const ranking: ParsedRanking = { summary: null, rows: [] };

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function fakeApi(overrides: Partial<PredictionApi> = {}): PredictionApi {
  return {
    acquireTarget: async () => ({ port: 8287, renew: async () => {}, release: async () => {} }),
    fetchSchedule: async () => schedule,
    startRun: async () => ({ ok: true, status: 200, contentType: "text/csv", text: "csv" }),
    parseRankingCsv: () => ranking,
    ...overrides,
  };
}

const input = {
  lookbackInput: "7",
  scan: { baseUrl: "http://localhost", portStart: 8287, portEnd: 8400, timeoutMs: 500 },
};

describe("prediction runs", () => {
  beforeEach(() => clearPredictionRuns());

  it("runs the simulation on the port the free-process search returns", async () => {
    const ports: number[] = [];
    await runPrediction(
      "NFL",
      input,
      fakeApi({
        acquireTarget: async () => ({ port: 8288, renew: async () => {}, release: async () => {} }),
        fetchSchedule: async (args) => {
          ports.push(args.port);
          return schedule;
        },
        startRun: async (args) => {
          ports.push(args.port);
          return { ok: true, status: 200, contentType: "text/csv", text: "csv" };
        },
      }),
    );

    expect(ports).toEqual([8288, 8288]);
    expect(getRunState("NFL")).toMatchObject({ phase: "ready", port: 8288 });
  });

  it("reports NO FREE PROCESS when no SportsNeurd process is free", async () => {
    const fetchSchedule = vi.fn(async () => schedule);
    await runPrediction("NFL", input, fakeApi({ acquireTarget: async () => null, fetchSchedule }));

    expect(fetchSchedule).not.toHaveBeenCalled();
    expect(getRunState("NFL")).toMatchObject({
      phase: "error",
      error: "NO FREE PROCESS TRY AGAIN LATER",
    });
  });

  it("keeps a completed run available after the caller has moved on", async () => {
    await runPrediction("NFL", input, fakeApi());

    expect(getRunState("NFL")).toMatchObject({
      phase: "ready",
      schedule,
      ranking,
      lookbackInput: "7",
    });
  });

  it("records the elapsed time from start until the results are ready", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(0);
      const simulation = deferred<{ ok: true; status: number; contentType: string | null; text: string }>();
      const running = runPrediction("NFL", input, fakeApi({ startRun: () => simulation.promise }));
      await vi.waitFor(() => expect(getRunState("NFL").phase).toBe("simulating"));

      vi.setSystemTime(65_000);
      simulation.resolve({ ok: true, status: 200, contentType: "text/csv", text: "csv" });
      await running;

      expect(getRunState("NFL").elapsedMillis).toBe(65_000);
    } finally {
      vi.useRealTimers();
    }
  });

  it("records the number of networks the simulation used", async () => {
    await runPrediction(
      "NFL",
      input,
      fakeApi({
        startRun: async () => ({ ok: true, status: 200, contentType: "text/csv", networksUsed: 4, text: "csv" }),
      }),
    );

    expect(getRunState("NFL").networksUsed).toBe(4);
  });

  it("reports simulating while the run is still in progress", async () => {
    const simulation = deferred<{ ok: true; status: number; contentType: string | null; text: string }>();
    const running = runPrediction("NFL", input, fakeApi({ startRun: () => simulation.promise }));

    await vi.waitFor(() => expect(getRunState("NFL").phase).toBe("simulating"));

    simulation.resolve({ ok: true, status: 200, contentType: "text/csv", text: "csv" });
    await running;
    expect(getRunState("NFL").phase).toBe("ready");
  });

  it("keeps the original start time when the view is remounted", async () => {
    const simulation = deferred<{ ok: true; status: number; contentType: string | null; text: string }>();
    const running = runPrediction("NFL", input, fakeApi({ startRun: () => simulation.promise }));
    await vi.waitFor(() => expect(getRunState("NFL").phase).toBe("simulating"));
    const startedAt = getRunState("NFL").startedAt;

    expect(typeof startedAt).toBe("number");
    await new Promise((resolve) => setTimeout(resolve, 5));
    expect(getRunState("NFL").startedAt).toBe(startedAt);

    simulation.resolve({ ok: true, status: 200, contentType: "text/csv", text: "csv" });
    await running;
    expect(getRunState("NFL").startedAt).toBe(startedAt);
  });

  it("runs two concurrent predictions on different processes", async () => {
    const gate = deferred<{ ok: true; status: number; contentType: string | null; text: string }>();
    const ports: number[] = [];
    const api = fakeApi({
      acquireTarget: async (_scan, reserved = new Set<number>()) => {
        const port = [8287, 8288].find((candidate) => !reserved.has(candidate)) ?? null;
        if (port !== null) reserved.add(port);
        return port === null ? null : { port, renew: async () => {}, release: async () => { reserved.delete(port); } };
      },
      startRun: async (request) => {
        ports.push(request.port);
        return gate.promise;
      },
    });

    const first = runPrediction("NFL", input, api);
    const second = runPrediction("NBA", input, api);
    await vi.waitFor(() => expect(ports).toHaveLength(2));
    gate.resolve({ ok: true, status: 200, contentType: "text/csv", text: "csv" });
    await Promise.all([first, second]);

    expect([...ports].sort()).toEqual([8287, 8288]);
  });

  it("releases a process when its prediction finishes", async () => {
    const ports: number[] = [];
    const api = fakeApi({
      acquireTarget: async (_scan, reserved = new Set<number>()) => {
        const port = [8287, 8288].find((candidate) => !reserved.has(candidate)) ?? null;
        if (port !== null) reserved.add(port);
        return port === null ? null : { port, renew: async () => {}, release: async () => { reserved.delete(port); } };
      },
      startRun: async (request) => {
        ports.push(request.port);
        return { ok: true, status: 200, contentType: "text/csv", text: "csv" };
      },
    });

    await runPrediction("NFL", input, api);
    await runPrediction("NBA", input, api);

    expect(ports).toEqual([8287, 8287]);
  });

  it("uses and releases a managed worker for predictions", async () => {
    const release = vi.fn(async () => {});
    const startRun = vi.fn(async () => ({ ok: true as const, status: 200, contentType: "text/csv", text: "csv" }));
    await runPrediction("NFL", input, fakeApi({
      acquireTarget: async () => ({ port: 8295, leaseId: "lease-1", renew: async () => {}, release }),
      startRun,
    }));

    expect(startRun).toHaveBeenCalledWith(expect.objectContaining({ port: 8295, leaseId: "lease-1" }));
    expect(release).toHaveBeenCalledOnce();
    expect(getRunState("NFL").phase).toBe("ready");
  });

  it("reports a managed worker release failure", async () => {
    await runPrediction("NFL", input, fakeApi({
      acquireTarget: async () => ({ port: 8295, renew: async () => {}, release: async () => { throw new Error("release failed"); } }),
    }));

    expect(getRunState("NFL").error).toContain("release failed");
  });

  it("does not start a simulation if its worker lease is lost", async () => {
    const release = vi.fn(async () => {});
    const startRun = vi.fn(async () => ({ ok: true as const, status: 200, contentType: null, text: "" }));
    await runPrediction("NFL", input, fakeApi({
      acquireTarget: async () => ({
        port: 8295, leaseId: "lease-1", release,
        renew: async () => { throw new Error("lease expired"); },
      }),
      startRun,
    }));

    expect(startRun).not.toHaveBeenCalled();
    expect(release).toHaveBeenCalledOnce();
    expect(getRunState("NFL").error).toContain("lease expired");
  });

  it("ignores a second start for the same sport while a run is in progress", async () => {
    let starts = 0;
    const simulation = deferred<{ ok: true; status: number; contentType: string | null; text: string }>();
    const api = fakeApi({
      startRun: () => {
        starts += 1;
        return simulation.promise;
      },
    });
    const first = runPrediction("NFL", input, api);
    await runPrediction("NFL", input, api);

    simulation.resolve({ ok: true, status: 200, contentType: "text/csv", text: "csv" });
    await first;
    expect(starts).toBe(1);
  });

  it("records the error when the simulation fails", async () => {
    await runPrediction(
      "NFL",
      input,
      fakeApi({
        startRun: async () => ({
          ok: false,
          status: 400,
          code: null,
          message: "no season",
          correlationId: null,
          details: [],
        }),
      }),
    );

    expect(getRunState("NFL")).toMatchObject({ phase: "error", error: "no season" });
  });

  it("keeps each sport's run separate", async () => {
    await runPrediction("NFL", input, fakeApi());

    expect(getRunState("NBA").phase).toBe("idle");
  });
});

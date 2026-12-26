import { afterEach, describe, expect, it, vi } from "vitest";
import { findFreeSportsneurdPort, scanPorts, startPolling } from "@/lib/scanner";
import type { Responder, RunStatus } from "@/lib/types";

const statusBody = { port: 8287, runs: [] };
const runningStatus = { port: 8287, runs: [{ state: "RUNNING" } as RunStatus] };

function routeFetch(routes: Record<string, () => Promise<Response>>) {
  return vi.fn(async (url: string) => {
    const route = routes[url];
    if (!route) {
      throw new TypeError("fetch failed");
    }
    return route();
  });
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("scanPorts", () => {
  it("probes every port in the inclusive range and keeps only responders", async () => {
    const fetchImpl = routeFetch({
      "http://localhost:8287/status": async () =>
        new Response(JSON.stringify(statusBody), { status: 200 }),
      "http://localhost:8288/status": async () =>
        new Response("<html>", { status: 200 }),
    });

    const results: Responder[] = await scanPorts({
      baseUrl: "http://localhost",
      portStart: 8287,
      portEnd: 8290,
      timeoutMs: 500,
      fetchImpl,
    });

    expect(fetchImpl).toHaveBeenCalledTimes(4);
    expect(results).toEqual([
      { kind: "sportsneurd", port: 8287, status: statusBody },
      { kind: "unknown", port: 8288 },
    ]);
  });
});

describe("findFreeSportsneurdPort", () => {
  it("does not select the manager as a worker", async () => {
    const fetchImpl = routeFetch({
      "http://localhost:8287/status": async () =>
        new Response(JSON.stringify({ ...statusBody, role: "manager" }), { status: 200 }),
    });
    expect(await findFreeSportsneurdPort({
      baseUrl: "http://localhost", portStart: 8287, portEnd: 8287, timeoutMs: 500, fetchImpl,
    })).toBeNull();
  });

  it("returns the lowest SportsNeurd port that has no running run", async () => {
    const fetchImpl = routeFetch({
      "http://localhost:8287/status": async () =>
        new Response(JSON.stringify(runningStatus), { status: 200 }),
      "http://localhost:8288/status": async () =>
        new Response(JSON.stringify(statusBody), { status: 200 }),
      "http://localhost:8289/status": async () =>
        new Response(JSON.stringify(statusBody), { status: 200 }),
    });

    const port = await findFreeSportsneurdPort({
      baseUrl: "http://localhost",
      portStart: 8287,
      portEnd: 8290,
      timeoutMs: 500,
      fetchImpl,
    });

    expect(port).toBe(8288);
  });

  it("skips reserved ports and reserves the port it returns", async () => {
    const fetchImpl = routeFetch({
      "http://localhost:8287/status": async () =>
        new Response(JSON.stringify(statusBody), { status: 200 }),
      "http://localhost:8288/status": async () =>
        new Response(JSON.stringify(statusBody), { status: 200 }),
    });
    const reserved = new Set([8287]);

    const port = await findFreeSportsneurdPort(
      {
        baseUrl: "http://localhost",
        portStart: 8287,
        portEnd: 8288,
        timeoutMs: 500,
        fetchImpl,
      },
      reserved,
    );

    expect(port).toBe(8288);
    expect(reserved.has(8288)).toBe(true);
  });

  it("returns null when every SportsNeurd process is busy and the other ports are not SportsNeurd", async () => {
    const fetchImpl = routeFetch({
      "http://localhost:8287/status": async () =>
        new Response(JSON.stringify(runningStatus), { status: 200 }),
      "http://localhost:8288/status": async () =>
        new Response("<html>", { status: 200 }),
    });

    const port = await findFreeSportsneurdPort({
      baseUrl: "http://localhost",
      portStart: 8287,
      portEnd: 8288,
      timeoutMs: 500,
      fetchImpl,
    });

    expect(port).toBeNull();
  });
});

describe("startPolling", () => {
  it("scans immediately and then once per interval until stopped", async () => {
    vi.useFakeTimers();
    const scan = vi.fn(async (): Promise<Responder[]> => []);
    const onResults = vi.fn();

    const stop = startPolling({ scan, intervalMs: 2000, onResults });
    await vi.advanceTimersByTimeAsync(0);
    expect(scan).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(2000);
    expect(scan).toHaveBeenCalledTimes(2);
    expect(onResults).toHaveBeenCalledTimes(2);

    stop();
    await vi.advanceTimersByTimeAsync(10000);
    expect(scan).toHaveBeenCalledTimes(2);
  });

  it("does not start a new scan while one is still running", async () => {
    vi.useFakeTimers();
    let finish: (value: Responder[]) => void = () => {};
    const scan = vi.fn(
      () =>
        new Promise<Responder[]>((resolve) => {
          finish = resolve;
        }),
    );

    const stop = startPolling({ scan, intervalMs: 100, onResults: vi.fn() });
    await vi.advanceTimersByTimeAsync(500);
    expect(scan).toHaveBeenCalledTimes(1);

    finish([]);
    await vi.advanceTimersByTimeAsync(0);
    stop();
  });
});

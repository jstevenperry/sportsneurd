import { afterEach, describe, expect, it, vi } from "vitest";
import { startRun } from "@/lib/run-client";

const base = {
  baseUrl: "http://localhost",
  port: 8287,
  sport: "mlb",
  body: { yearsToTrainNetwork: [2020] },
};

afterEach(() => {
  vi.restoreAllMocks();
});

const urlOf = (mock: { mock: { calls: unknown[][] } }) =>
  mock.mock.calls[0]?.[0];

describe("startRun", () => {
  it("posts single training to /{sport}/networks and expects 200", async () => {
    const fetchImpl = vi.fn(
      async () =>
        new Response('{"id":"abc"}', {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );

    const result = await startRun({
      ...base,
      runType: "SINGLE_TRAINING",
      fetchImpl,
    });

    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8287/mlb/networks",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify(base.body),
      }),
    );
    expect(result).toEqual({
      ok: true,
      status: 200,
      contentType: "application/json",
      text: '{"id":"abc"}',
    });
  });

  it("posts batch training to /{sport}/networks/batch and expects 202", async () => {
    const fetchImpl = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(
      async () => new Response("", { status: 202 }),
    );

    const result = await startRun({
      ...base,
      runType: "BATCH_TRAINING",
      fetchImpl,
    });

    expect(urlOf(fetchImpl)).toBe("http://localhost:8287/mlb/networks/batch");
    expect(result.ok).toBe(true);
  });

  it("posts simulation to /{sport}/simulations and returns the CSV text", async () => {
    const fetchImpl = vi.fn(
      async () =>
        new Response("team,round\nA,1\n", {
          status: 200,
          headers: { "Content-Type": "text/csv", "X-Networks-Used": "3" },
        }),
    );

    const result = await startRun({
      ...base,
      runType: "SIMULATION",
      fetchImpl,
    });

    expect(urlOf(fetchImpl)).toBe("http://localhost:8287/mlb/simulations");
    expect(result).toEqual({
      ok: true,
      status: 200,
      contentType: "text/csv",
      networksUsed: 3,
      text: "team,round\nA,1\n",
    });
  });

  it("returns the server error body including details", async () => {
    const errorBody = {
      code: "VALIDATION_ERROR",
      message: "Request is invalid",
      correlationId: "c-1",
      details: ["yearsToTrainNetwork: field required", "bad value"],
    };
    const fetchImpl = vi.fn(
      async () =>
        new Response(JSON.stringify(errorBody), {
          status: 422,
          headers: { "Content-Type": "application/json" },
        }),
    );

    const result = await startRun({
      ...base,
      runType: "SINGLE_TRAINING",
      fetchImpl,
    });

    expect(result).toEqual({
      ok: false,
      status: 422,
      code: "VALIDATION_ERROR",
      message: "Request is invalid",
      correlationId: "c-1",
      details: ["yearsToTrainNetwork: field required", "bad value"],
    });
  });

  it("reports a worker lease rejection", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ detail: "worker lease expired" }), { status: 409 }));
    const result = await startRun({ ...base, runType: "SIMULATION", leaseId: "lease-1", fetchImpl });
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.message).toBe("worker lease expired");
  });

  it("treats a 200 for batch training (expects 202) as a failure", async () => {
    const fetchImpl = vi.fn(async () => new Response("ok", { status: 200 }));

    const result = await startRun({
      ...base,
      runType: "BATCH_TRAINING",
      fetchImpl,
    });

    expect(result.ok).toBe(false);
  });

  it("reports an unreachable server without throwing", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });

    const result = await startRun({
      ...base,
      runType: "SIMULATION",
      fetchImpl,
    });

    expect(result).toEqual({
      ok: false,
      status: null,
      code: null,
      message: "Could not reach SportsNeurd on port 8287.",
      correlationId: null,
      details: [],
    });
  });
});

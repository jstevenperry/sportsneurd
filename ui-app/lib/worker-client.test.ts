import { describe, expect, it, vi } from "vitest";
import { acquireWorker } from "@/lib/worker-client";
import type { Responder } from "@/lib/types";

const manager: Responder = {
  kind: "sportsneurd", port: 8287,
  status: { port: 8287, startedAtMillis: 0, runs: [], role: "manager" },
};

describe("acquireWorker", () => {
  it("uses the manager to acquire and release a worker", async () => {
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ port: 8288, leaseId: "lease-1", leaseSeconds: 900 }), { status: 200 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const lease = await acquireWorker("http://localhost", [manager], new Set(), fetchImpl);
    expect(lease?.port).toBe(8288);
    expect(lease?.leaseId).toBe("lease-1");
    await lease?.renew();
    await lease?.release();
    expect(fetchImpl).toHaveBeenNthCalledWith(1, "http://localhost:8287/manager/workers/acquire", expect.objectContaining({ method: "POST" }));
    expect(fetchImpl).toHaveBeenNthCalledWith(2, "http://localhost:8287/manager/workers/8288/renew", expect.objectContaining({
      method: "POST", body: JSON.stringify({ leaseId: "lease-1" }),
    }));
    expect(fetchImpl).toHaveBeenNthCalledWith(3, "http://localhost:8287/manager/workers/8288/release", expect.objectContaining({
      method: "POST", body: JSON.stringify({ leaseId: "lease-1" }),
    }));
  });

  it("surfaces manager failures instead of silently using an unmanaged process", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ message: "No free port" }), { status: 503 }));
    await expect(acquireWorker("http://localhost", [manager], new Set(), fetchImpl)).rejects.toThrow("No free port");
  });

  it("uses and releases an idle manual process when no manager is present", async () => {
    const responders: Responder[] = [
      { kind: "sportsneurd", port: 8289, status: { port: 8289, startedAtMillis: 0, runs: [] } },
      { kind: "sportsneurd", port: 8288, status: { port: 8288, startedAtMillis: 0, runs: [] } },
    ];
    const reserved = new Set<number>();
    const first = await acquireWorker("http://localhost", responders, reserved);
    const second = await acquireWorker("http://localhost", responders, reserved);
    expect([first?.port, second?.port]).toEqual([8288, 8289]);
    await first?.release();
    expect((await acquireWorker("http://localhost", responders, reserved))?.port).toBe(8288);
  });

  it("does not use a managed worker without its manager", async () => {
    const worker: Responder = {
      kind: "sportsneurd", port: 8288,
      status: { port: 8288, startedAtMillis: 0, runs: [], role: "worker" },
    };
    expect(await acquireWorker("http://localhost", [worker], new Set())).toBeNull();
    const manual: Responder = {
      kind: "sportsneurd", port: 8289,
      status: { port: 8289, startedAtMillis: 0, runs: [] },
    };
    expect((await acquireWorker("http://localhost", [worker, manual], new Set()))?.port).toBe(8289);
  });

  it("reports a failed lease release", async () => {
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ port: 8288, leaseId: "lease-1", leaseSeconds: 900 }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ message: "Release failed" }), { status: 500 }));
    const lease = await acquireWorker("http://localhost", [manager], new Set(), fetchImpl);
    await expect(lease?.release()).rejects.toThrow("Release failed");
  });
});

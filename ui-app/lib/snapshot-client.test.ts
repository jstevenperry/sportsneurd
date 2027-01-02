import { describe, expect, it, vi } from "vitest";
import { startPredictionsSnapshot } from "@/lib/snapshot-client";

describe("startPredictionsSnapshot", () => {
  it("posts to the snapshot endpoint with the worker lease and reports it started", async () => {
    const fetchImpl = vi.fn(async () =>
      new Response(JSON.stringify({ state: "RUNNING" }), { status: 202 }),
    );

    const outcome = await startPredictionsSnapshot("http://localhost", 8287, "nfl", fetchImpl, "lease-1");

    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8287/admin/predictions/snapshot?sport=nfl",
      expect.objectContaining({
        method: "POST",
        headers: { "X-Worker-Lease": "lease-1" },
      }),
    );
    expect(outcome.ok).toBe(true);
  });

  it("returns the backend message when a snapshot is already running", async () => {
    const fetchImpl = vi.fn(async () =>
      new Response(
        JSON.stringify({ code: "conflict", message: "A predictions snapshot is already running." }),
        { status: 409 },
      ),
    );

    const outcome = await startPredictionsSnapshot("http://localhost", 8287, "nfl", fetchImpl);

    expect(outcome).toEqual({ ok: false, message: "A predictions snapshot is already running." });
  });

  it("reports when the backend cannot be reached", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });

    const outcome = await startPredictionsSnapshot("http://localhost", 8287, "nfl", fetchImpl);

    expect(outcome).toEqual({ ok: false, message: "Could not reach SportsNeurd on port 8287." });
  });
});

import { describe, expect, it, vi } from "vitest";
import { fetchJobs } from "@/lib/jobs-client";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("fetchJobs", () => {
  it("reads the job list from the manager", async () => {
    const jobs = [
      {
        name: "predictions-snapshot",
        times: ["12:00"],
        nextRunAt: "2026-01-02T12:00:00-06:00",
        runningSince: null,
        runs: [],
      },
    ];
    const fetchImpl = vi.fn(async () => jsonResponse(200, { jobs }));

    const result = await fetchJobs({ baseUrl: "http://localhost", port: 8290, fetchImpl });

    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8290/admin/jobs",
      expect.objectContaining({ method: "GET" }),
    );
    expect(result).toEqual(jobs);
  });

  it("reports the manager's error message", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(500, { message: "Job history is unreadable." }),
    );

    await expect(
      fetchJobs({ baseUrl: "http://localhost", port: 8290, fetchImpl }),
    ).rejects.toThrow("Job history is unreadable.");
  });
});

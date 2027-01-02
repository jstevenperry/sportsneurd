import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AutomaticJobsView } from "@/components/AutomaticJobsView";

const jobs = [
  {
    name: "predictions-snapshot",
    times: ["12:00"],
    nextRunAt: "2026-01-02T12:00:00-06:00",
    runningSince: null,
    runs: [
      {
        startedAt: "2026-01-01T12:00:00-06:00",
        finishedAt: "2026-01-01T12:10:30-06:00",
        durationSeconds: 630,
        outcome: "completed",
        error: null,
      },
      {
        startedAt: "2025-12-31T12:00:00-06:00",
        finishedAt: "2025-12-31T12:00:05-06:00",
        durationSeconds: 5,
        outcome: "failed",
        error: "boom",
      },
    ],
  },
  {
    name: "odds",
    times: ["06:00", "14:00"],
    nextRunAt: "2026-01-01T14:00:00-06:00",
    runningSince: "2026-01-01T06:00:00-06:00",
    runs: [],
  },
];

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AutomaticJobsView", () => {
  it("shows one card per job with its schedule and recent runs", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { jobs }));

    const { container } = render(
      <AutomaticJobsView baseUrl="http://localhost" port={8290} fetchImpl={fetchImpl} />,
    );

    expect(await screen.findByText("predictions-snapshot")).toBeTruthy();
    expect(container.querySelectorAll("article.job-card")).toHaveLength(2);
    expect(screen.getByText("06:00, 14:00")).toBeTruthy();
    expect(screen.getByText("Running since")).toBeTruthy();
    expect(screen.getByText("10m 30s")).toBeTruthy();
    expect(screen.getByText("Failed")).toBeTruthy();
    expect(screen.getByText("No runs recorded yet.")).toBeTruthy();
  });

  it("shows the manager error when the jobs cannot be loaded", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(500, { message: "Unavailable." }));

    render(<AutomaticJobsView baseUrl="http://localhost" port={8290} fetchImpl={fetchImpl} />);

    expect(await screen.findByText("Unavailable.")).toBeTruthy();
  });

  it("shows a waiting message when no manager is found", () => {
    render(<AutomaticJobsView baseUrl="http://localhost" port={null} />);

    expect(screen.getByText("No SportsNeurd manager found.")).toBeTruthy();
  });
});

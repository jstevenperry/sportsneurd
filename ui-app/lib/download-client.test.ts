import { describe, expect, it, vi } from "vitest";
import {
  downloadEtaSeconds,
  downloadYearOptions,
  fetchDownloadJob,
  seasonParam,
  startDownload,
  startOddsDownload,
} from "@/lib/download-client";

describe("downloadEtaSeconds", () => {
  it("uses the 1 second NCAABB interval and the 15 second default for other sports", () => {
    expect(downloadEtaSeconds(0, 4, "NCAABB")).toBe(5);
    expect(downloadEtaSeconds(0, 4, "nba")).toBe(75);
    expect(downloadEtaSeconds(0, 4)).toBe(75);
  });
});

describe("startOddsDownload", () => {
  it("posts the sport and returns the synchronous outcome and message", async () => {
    const fetchImpl = vi.fn(
      async () =>
        new Response(
          JSON.stringify({ jobId: "j", sport: "NBA", outcome: "COMPLETED", message: "Saved odds." }),
          { status: 200 },
        ),
    );

    const result = await startOddsDownload("http://localhost", 8287, "NBA", fetchImpl);

    expect(result).toEqual({ ok: true, outcome: "COMPLETED", message: "Saved odds." });
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8287/admin/odds/downloads?sport=NBA",
      { method: "POST" },
    );
  });

  it("reports the server message on failure", async () => {
    const fetchImpl = async () =>
      new Response(JSON.stringify({ message: "NO ODDS SPORT KEY FOR MLB" }), { status: 400 });

    const result = await startOddsDownload("http://localhost", 8287, "MLB", fetchImpl);

    expect(result).toEqual({ ok: false, message: "NO ODDS SPORT KEY FOR MLB" });
  });

  it("reports an unreachable process", async () => {
    const fetchImpl = async () => {
      throw new TypeError("network down");
    };

    const result = await startOddsDownload("http://localhost", 8287, "NBA", fetchImpl);

    expect(result).toEqual({ ok: false, message: "Could not reach SportsNeurd on port 8287." });
  });
});

describe("downloadYearOptions", () => {
  it("lists years from the current year down to 2000", () => {
    const years = downloadYearOptions(2026);
    expect(years[0]).toBe(2026);
    expect(years[years.length - 1]).toBe(2000);
    expect(years).toHaveLength(27);
  });
});

describe("seasonParam", () => {
  it("sends ALL when ALL is selected", () => {
    expect(seasonParam(["2010", "ALL"])).toBe("ALL");
  });

  it("sends sorted comma-separated years", () => {
    expect(seasonParam(["2010", "2008"])).toBe("2008,2010");
  });
});

describe("startDownload", () => {
  it("posts sport and season as query parameters without a season type", async () => {
    const fetchImpl = vi.fn(
      async () => new Response(JSON.stringify({ jobId: "job-1" }), { status: 202 }),
    );

    const result = await startDownload("http://localhost", 8287, "NFL", ["2008"], fetchImpl);

    expect(result).toEqual({ ok: true, jobId: "job-1" });
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8287/admin/downloads?sport=NFL&season=2008",
      { method: "POST" },
    );
  });

  it("reports the server message on failure", async () => {
    const fetchImpl = async () =>
      new Response(JSON.stringify({ message: "already running" }), { status: 409 });

    const result = await startDownload("http://localhost", 8287, "NFL", ["ALL"], fetchImpl);

    expect(result).toEqual({ ok: false, message: "already running" });
  });
});

describe("fetchDownloadJob", () => {
  it("maps the job status, failed teams and last error", async () => {
    const fetchImpl = async () =>
      new Response(
        JSON.stringify({
          jobId: "job-1",
          state: "FAILED",
          filesWritten: 3,
          failedRequests: 1,
          failedTeams: [{ season: 2008, abbreviation: "DAL", error: "boom" }],
          lastError: "HTTP 401",
          elapsedSeconds: 12.5,
        }),
        { status: 200 },
      );

    const job = await fetchDownloadJob("http://localhost", 8287, "job-1", fetchImpl);

    expect(job).toEqual({
      jobId: "job-1",
      state: "FAILED",
      filesWritten: 3,
      failedRequests: 1,
      failedTeams: [{ season: 2008, abbreviation: "DAL", error: "boom" }],
      lastError: "HTTP 401",
      elapsedSeconds: 12.5,
    });
  });

  it("returns null when the process is unreachable", async () => {
    const fetchImpl = async () => {
      throw new TypeError("network down");
    };

    expect(await fetchDownloadJob("http://localhost", 8287, "job-1", fetchImpl)).toBeNull();
  });
});

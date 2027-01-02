import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { startPolling } from "@/lib/scanner";

vi.mock("next/image", () => ({
  default: ({
    priority,
    alt = "",
    ...props
  }: React.ImgHTMLAttributes<HTMLImageElement> & { priority?: boolean }) => {
    void priority;
    // eslint-disable-next-line @next/next/no-img-element
    return <img alt={alt} {...props} />;
  },
}));

vi.mock("@/components/ProcessList", () => ({
  ProcessList: ({ onSelect }: { onSelect: (port: number) => void }) =>
    <button onClick={() => onSelect(8290)}>Process list</button>,
}));

vi.mock("@/components/RunForm", () => ({
  RunForm: () => <div>Run form</div>,
}));

vi.mock("@/components/PredictionsView", () => ({
  PredictionsView: () => <div>Predictions view</div>,
}));

vi.mock("@/components/RunTable", () => ({
  RunTable: () => <div>Run table</div>,
}));

vi.mock("@/components/AdminView", () => ({
  AdminView: () => <div>Admin view</div>,
}));

vi.mock("@/components/AutomaticJobsView", () => ({
  AutomaticJobsView: () => <div>Automatic jobs view</div>,
}));

vi.mock("@/lib/scanner", () => ({
  scanPorts: vi.fn(),
  startPolling: vi.fn(() => () => {}),
}));

import Home from "./page";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.mocked(startPolling).mockImplementation(() => () => {});
});

describe("Home header", () => {
  it("places the banner before the title and the icon after it", () => {
    render(<Home />);

    const banner = screen.getByAltText("SportsNeurd banner");
    const title = screen.getByRole("heading", { name: "SportsNeurd Control" });
    const icon = screen.getByAltText("Brain Sports Analytics icon");
    expect(Array.from(title.parentElement?.children ?? [])).toEqual([banner, title, icon]);
  });
});

describe("Home sidebar", () => {
  it("shows process statistics when the manager is selected", async () => {
    vi.mocked(startPolling).mockImplementation(({ onResults }) => {
      onResults([
        { kind: "sportsneurd", port: 8290, status: { port: 8290, startedAtMillis: 0, runs: [], role: "manager", managerId: "manager" } },
        { kind: "sportsneurd", port: 8291, status: { port: 8291, startedAtMillis: 0, runs: [], role: "worker", managerId: "manager" } },
      ]);
      return () => {};
    });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
      cpuSeconds: 1, sampledAt: 1, cpuCount: 4, memoryBytes: 512,
      systemMemoryBytes: 1024, threads: 2, uptimeSeconds: 30,
    }), { status: 200 })));
    render(<Home />);
    fireEvent.click(screen.getByText("Process list"));

    expect(screen.getByRole("region", { name: /manager.*8290/i })).toBeTruthy();
    expect(screen.getByRole("region", { name: /worker.*8291/i })).toBeTruthy();
    await waitFor(() => expect(screen.getAllByText("MEMORY 50.0%")).toHaveLength(2));

    const startRun = screen.getByRole("button", { name: "START RUN" });
    const shutdown = screen.getByRole("button", { name: /shut down process/i });
    expect(shutdown.nextElementSibling).toBe(startRun);
    expect(screen.getByRole("complementary").contains(startRun)).toBe(false);

    fireEvent.click(startRun);
    expect(screen.getByText("Run form")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /shut down process/i })).toBeNull();
  });

  it("shows a managed worker's logs in its process view", async () => {
    vi.mocked(startPolling).mockImplementation(({ onResults }) => {
      onResults([{ kind: "sportsneurd", port: 8290, status: { port: 8290, startedAtMillis: 0, runs: [], role: "worker", pid: 5678 } }]);
      return () => {};
    });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ text: "worker startup", offset: 14 }), { status: 200 })));
    render(<Home />);
    fireEvent.click(screen.getByText("Process list"));

    expect(screen.getByText("5678")).toBeTruthy();
    expect(screen.getByText("PID")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "START RUN" })).toBeNull();
    await waitFor(() => expect((screen.getByRole("textbox", { name: /log tail/i }) as HTMLTextAreaElement).value).toBe("worker startup"));
  });

  it("places the process list below its heading", () => {
    render(<Home />);

    const analytics = screen.getByRole("heading", { name: "Analytics" });
    const processes = screen.getByRole("heading", { name: "Processes" });
    const processList = screen.getByText("Process list");

    expect(analytics.nextElementSibling?.nextElementSibling).toBe(processes);
    expect(processes.nextElementSibling).toBe(processList);
  });

  it("defaults analytics to 90 seconds and preserves a changed interval across sports", () => {
    render(<Home />);

    const sports = screen.getByRole("heading", { name: "Analytics" }).nextElementSibling;
    if (!(sports instanceof HTMLElement)) throw new Error("Missing analytics sports");
    fireEvent.click(within(sports).getByRole("button", { name: "NFL" }));

    const refresh = screen.getByRole("combobox", { name: "Refresh interval" });
    expect(refresh).toHaveProperty("value", "90000");

    fireEvent.change(refresh, { target: { value: "60000" } });
    fireEvent.click(within(sports).getByRole("button", { name: "NBA" }));
    expect(screen.getByRole("combobox", { name: "Refresh interval" })).toHaveProperty("value", "60000");
  });

  it("keeps analytics data when navigating away and back", async () => {
    vi.mocked(startPolling).mockImplementation(({ onResults }) => {
      onResults([{ kind: "sportsneurd", port: 8290, status: { port: 8290, startedAtMillis: 0, runs: [] } }]);
      return () => {};
    });
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({
      sport: "nfl", totalNetworks: 3, networksByTrainingYear: [], networksByEvaluationYear: [],
      networksByTrainingYears: [], networksByEvaluationYears: [],
    }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<Home />);

    const analytics = screen.getByRole("heading", { name: "Analytics" }).nextElementSibling;
    const predictions = screen.getByRole("heading", { name: "Predictions" }).nextElementSibling;
    if (!(analytics instanceof HTMLElement) || !(predictions instanceof HTMLElement)) {
      throw new Error("Missing sport lists");
    }
    fireEvent.click(within(analytics).getByRole("button", { name: "NFL" }));
    expect(await screen.findByText("3", { selector: "strong" })).toBeTruthy();

    fireEvent.click(within(predictions).getByRole("button", { name: "NFL" }));
    fireEvent.click(within(analytics).getByRole("button", { name: "NFL" }));

    expect(screen.getByText("3", { selector: "strong" })).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("Home ADMIN section", () => {
  it("opens the SETTINGS view from the sidebar", () => {
    render(<Home />);

    fireEvent.click(screen.getByRole("button", { name: "SETTINGS" }));

    expect(screen.getByText("Admin view")).toBeTruthy();
  });

  it("opens the AUTOMATIC JOBS view from the sidebar", () => {
    render(<Home />);

    fireEvent.click(screen.getByRole("button", { name: "AUTOMATIC JOBS" }));

    expect(screen.getByText("Automatic jobs view")).toBeTruthy();
    expect(screen.queryByText("Admin view")).toBeNull();
  });
});

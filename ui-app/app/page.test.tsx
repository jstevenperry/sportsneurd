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
  it("shows a managed worker's logs in its process view", async () => {
    vi.mocked(startPolling).mockImplementation(({ onResults }) => {
      onResults([{ kind: "sportsneurd", port: 8290, status: { port: 8290, startedAtMillis: 0, runs: [], role: "worker" } }]);
      return () => {};
    });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ text: "worker startup", offset: 14 }), { status: 200 })));
    render(<Home />);
    fireEvent.click(screen.getByText("Process list"));

    await waitFor(() => expect((screen.getByRole("textbox", { name: /log tail/i }) as HTMLTextAreaElement).value).toBe("worker startup"));
  });

  it("places START RUN below Analytics", () => {
    render(<Home />);

    const aside = screen.getByRole("complementary");
    const startRun = screen.getByRole("button", { name: "START RUN" });
    const analyticsHeading = screen.getByRole("heading", { name: "Analytics" });

    expect(aside.contains(startRun)).toBe(true);
    const children = Array.from(aside.children);
    expect(children.indexOf(startRun)).toBeGreaterThan(
      children.indexOf(analyticsHeading),
    );
  });

  it("places the process list between Analytics and START RUN", () => {
    render(<Home />);

    const analytics = screen.getByRole("heading", { name: "Analytics" });
    const processes = screen.getByRole("heading", { name: "Processes" });
    const processList = screen.getByText("Process list");
    const startRun = screen.getByRole("button", { name: "START RUN" });

    expect(analytics.nextElementSibling?.nextElementSibling).toBe(processes);
    expect(processes.nextElementSibling).toBe(processList);
    expect(processList.nextElementSibling).toBe(startRun);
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

import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProcessDashboard } from "@/components/ProcessDashboard";
import type { Responder, RunStatus } from "@/lib/types";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const manager: Responder = {
  kind: "sportsneurd", port: 8287,
  status: { port: 8287, startedAtMillis: 1000, runs: [], role: "manager", managerId: "owner", pid: 1234 },
};
const worker: Responder = {
  kind: "sportsneurd", port: 8288,
  status: { port: 8288, startedAtMillis: 2000, runs: [], role: "worker", managerId: "owner", pid: 5678 },
};

describe("ProcessDashboard", () => {
  it("shows each process's read and write rates from successive samples", async () => {
    vi.useFakeTimers();
    const counts = new Map<string, number>();
    const fetchImpl = vi.fn(async (url: string) => {
      const count = counts.get(url) ?? 0;
      counts.set(url, count + 1);
      const workerSample = url.includes(":8288/");
      const readRate = workerSample ? 3 : 1.5;
      const writeRate = workerSample ? 4 : 2.5;
      return new Response(JSON.stringify({
        cpuSeconds: count, sampledAt: 100 + count * 2, cpuCount: 4, memoryBytes: 512,
        systemMemoryBytes: 1024, threads: 2, uptimeSeconds: 30,
        diskReadBytes: count * readRate * 2 * 1024 ** 2,
        diskWriteBytes: count * writeRate * 2 * 1024 ** 2,
      }));
    });
    render(<ProcessDashboard manager={manager} responders={[manager, worker]} baseUrl="http://localhost" fetchImpl={fetchImpl} />);
    const managerCard = screen.getByRole("region", { name: /manager.*8287/i });
    const workerCard = screen.getByRole("region", { name: /worker.*8288/i });

    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(within(managerCard).getByLabelText("Disk read rate unavailable")).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(within(managerCard).getByRole("img", { name: "Disk read 1.500 MiB/s" })).toBeTruthy();
    expect(within(managerCard).getByRole("img", { name: "Disk write 2.500 MiB/s" })).toBeTruthy();
    expect(within(workerCard).getByRole("img", { name: "Disk read 3.000 MiB/s" })).toBeTruthy();
    expect(within(workerCard).getByRole("img", { name: "Disk write 4.000 MiB/s" })).toBeTruthy();
  });

  it("keeps other metrics available when an older process has no disk counters", async () => {
    vi.useFakeTimers();
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({
      cpuSeconds: 1, sampledAt: 1, cpuCount: 4, memoryBytes: 512,
      systemMemoryBytes: 1024, threads: 2, uptimeSeconds: 30,
    })));
    render(<ProcessDashboard manager={manager} responders={[manager]} baseUrl="http://localhost" fetchImpl={fetchImpl} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByLabelText("Disk read rate unavailable")).toBeTruthy();
    expect(screen.getByLabelText("Disk write rate unavailable")).toBeTruthy();
    expect(screen.getByText("MEMORY 50.0%")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("defaults to two seconds and polls at the selected interval", async () => {
    vi.useFakeTimers();
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({
      cpuSeconds: 1, sampledAt: 1, cpuCount: 4, memoryBytes: 512,
      systemMemoryBytes: 1024, threads: 2, uptimeSeconds: 30,
    })));
    render(<ProcessDashboard manager={manager} responders={[manager]} baseUrl="http://localhost" fetchImpl={fetchImpl} />);
    expect(screen.queryByText(/CPU uses 100% per logical core/i)).toBeNull();
    const dropdown = screen.getByRole("combobox", { name: /refresh interval/i }) as HTMLSelectElement;
    expect(dropdown.closest(".process-dashboard-heading")).toBe(
      screen.getByRole("heading", { name: "Process statistics" }).parentElement,
    );
    expect(dropdown.value).toBe("2000");
    expect(Array.from(dropdown.options, (option) => option.value)).toEqual(["2000", "5000", "10000", "20000", "30000"]);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1999); });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(fetchImpl).toHaveBeenCalledTimes(2);
    fireEvent.change(dropdown, { target: { value: "5000" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(fetchImpl).toHaveBeenCalledTimes(3);
    await act(async () => { await vi.advanceTimersByTimeAsync(4999); });
    expect(fetchImpl).toHaveBeenCalledTimes(3);
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(fetchImpl).toHaveBeenCalledTimes(4);
  });

  it("shows only the manager and its own workers with sampled process metrics", async () => {
    vi.useFakeTimers();
    const other: Responder = {
      kind: "sportsneurd", port: 8289,
      status: { port: 8289, startedAtMillis: 0, runs: [], role: "worker", managerId: "other" },
    };
    const metrics = {
      cpuSeconds: 4, sampledAt: 100, cpuCount: 4, memoryBytes: 1024 ** 3,
      systemMemoryBytes: 8 * 1024 ** 3, threads: 8, uptimeSeconds: 125,
    };
    const counts = new Map<string, number>();
    const fetchImpl = vi.fn(async (url: string) => {
      const count = counts.get(url) ?? 0;
      counts.set(url, count + 1);
      return new Response(JSON.stringify(count ? { ...metrics, cpuSeconds: 6, sampledAt: 102 } : metrics));
    });
    render(
      <ProcessDashboard
        manager={manager} responders={[manager, worker, other]}
        baseUrl="http://localhost" fetchImpl={fetchImpl}
      />,
    );

    const card = screen.getByRole("region", { name: /manager.*8287/i });
    expect(within(card).getByRole("heading", { name: /PID 1234/ })).toBeTruthy();
    const labels = within(card).getAllByText(/^(CPU|Memory|Threads|Uptime)$/);
    expect(labels).toHaveLength(3);
    expect(labels.every((label) => label.classList.contains("pill-label"))).toBe(true);
    expect(within(screen.getByRole("region", { name: /worker.*8288/i })).getByRole("heading", { name: /PID 5678/ })).toBeTruthy();
    expect(screen.queryByRole("region", { name: /8289/ })).toBeNull();
    expect(within(card).getByRole("img", { name: "CPU: —" }).querySelector(".process-gauge-needle")).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(within(card).getByText("CPU 100.0%")).toBeTruthy();
    expect(within(card).getByText("MEMORY 12.5%")).toBeTruthy();
    const cpuGauge = within(card).getByRole("img", { name: "CPU: 100.0%" });
    const memoryGauge = within(card).getByRole("img", { name: "Memory: 12.5%" });
    expect(cpuGauge.parentElement?.querySelector(".pill-label")).toBeNull();
    expect(memoryGauge.parentElement?.querySelector(".pill-label")).toBeNull();
    expect(Number.parseFloat(cpuGauge.querySelector(".process-gauge-needle")?.getAttribute("transform")?.slice(7) ?? "")).toBeCloseTo(-30);
    expect(memoryGauge.querySelector(".process-gauge-needle")?.getAttribute("transform")).toBe("rotate(-67.5 60 65)");
    expect(cpuGauge.querySelectorAll(".process-gauge-tick")).toHaveLength(11);
    expect(Array.from(cpuGauge.querySelectorAll(".process-gauge-mark"), (mark) => mark.textContent)).toEqual(["0", "60", "120", "180", "240", "300"]);
    expect(Array.from(memoryGauge.querySelectorAll(".process-gauge-mark"), (mark) => mark.textContent)).toEqual(["0", "20", "40", "60", "80", "100"]);
    expect(cpuGauge.querySelector(".process-gauge-hub")).toBeTruthy();
    const memoryReadout = within(card).getByRole("img", { name: "1024.0 MiB" });
    expect(Array.from(memoryReadout.querySelectorAll("[data-digit]"), (digit) => digit.getAttribute("data-digit"))).toEqual(["1", "0", "2", "4", "0"]);
    expect(memoryReadout.querySelector('[data-separator="."]')).toBeTruthy();
    expect(within(card).getByRole("img", { name: "8 threads" }).querySelectorAll(".segment-on")).toHaveLength(7);
    const uptimeReadout = within(card).getByRole("img", { name: "00:02:05" });
    expect(Array.from(uptimeReadout.querySelectorAll("[data-digit]"), (digit) => digit.getAttribute("data-digit"))).toEqual(["0", "0", "0", "2", "0", "5"]);
    expect(uptimeReadout.querySelectorAll('[data-separator=":"]')).toHaveLength(2);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(within(card).getByRole("img", { name: "00:02:06" })).toBeTruthy();
  });

  it("shows CPU use above 100% on a 300% scale", async () => {
    vi.useFakeTimers();
    const first = { cpuSeconds: 1, sampledAt: 1, cpuCount: 4, memoryBytes: 512, systemMemoryBytes: 1024, threads: 2, uptimeSeconds: 30 };
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(first)))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ...first, cpuSeconds: 5, sampledAt: 3 })));
    render(<ProcessDashboard manager={manager} responders={[manager]} baseUrl="http://localhost" fetchImpl={fetchImpl} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    const gauge = screen.getByRole("img", { name: "CPU: 200.0%" });
    expect(Number.parseFloat(gauge.querySelector(".process-gauge-needle")?.getAttribute("transform")?.slice(7) ?? "")).toBeCloseTo(30);
  });

  it("warns at 300%, preserves higher readings, and clears the warning below the limit", async () => {
    vi.useFakeTimers();
    const first = { cpuSeconds: 0, sampledAt: 0, cpuCount: 12, memoryBytes: 1024, systemMemoryBytes: 1024, threads: 2, uptimeSeconds: 30 };
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(first)))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ...first, cpuSeconds: 2, sampledAt: 1 })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ...first, cpuSeconds: 5, sampledAt: 2 })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ...first, cpuSeconds: 10, sampledAt: 3 })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ...first, cpuSeconds: 12, sampledAt: 4 })));
    render(<ProcessDashboard manager={manager} responders={[manager]} baseUrl="http://localhost" fetchImpl={fetchImpl} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("img", { name: "CPU: —" }).closest(".process-gauge")?.classList.contains("process-gauge-limit")).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.getByRole("img", { name: "CPU: 200.0%" }).closest(".process-gauge")?.classList.contains("process-gauge-limit")).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    const atLimit = screen.getByRole("img", { name: "CPU: 300.0%" });
    expect(atLimit.closest(".process-gauge")?.classList.contains("process-gauge-limit")).toBe(true);
    expect(atLimit.querySelector(".process-gauge-needle")?.getAttribute("transform")).toBe("rotate(90 60 65)");
    expect(screen.getByRole("img", { name: "Memory: 100.0%" }).closest(".process-gauge")?.classList.contains("process-gauge-limit")).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    const aboveLimit = screen.getByRole("img", { name: "CPU: 500.0%" });
    expect(aboveLimit.closest(".process-gauge")?.classList.contains("process-gauge-limit")).toBe(true);
    expect(aboveLimit.querySelector(".process-gauge-needle")?.getAttribute("transform")).toBe("rotate(90 60 65)");
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.getByRole("img", { name: "CPU: 200.0%" }).closest(".process-gauge")?.classList.contains("process-gauge-limit")).toBe(false);
  });

  it("shows both gauges beside the stacked process statistics and updates the thread count", async () => {
    vi.useFakeTimers();
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({
        cpuSeconds: 1, sampledAt: 1, cpuCount: 4, memoryBytes: 1024 ** 2,
        systemMemoryBytes: 8 * 1024 ** 2, threads: 120, uptimeSeconds: 30,
      })))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        cpuSeconds: 2, sampledAt: 11, cpuCount: 4, memoryBytes: 2 * 1024 ** 2,
        systemMemoryBytes: 8 * 1024 ** 2, threads: 42, uptimeSeconds: 40,
      })));
    const { container } = render(<ProcessDashboard manager={manager} responders={[manager]} baseUrl="http://localhost" fetchImpl={fetchImpl} />);
    const row = container.querySelector(".process-summary");
    const cpu = screen.getByRole("img", { name: "CPU: —" });
    const memory = screen.getByRole("img", { name: "Memory: —" });
    const missing = screen.getByRole("img", { name: "Thread count unavailable" });
    if (!(row instanceof HTMLElement)) throw new Error("Missing process summary");
    const gauges = row.querySelector(".process-gauges");
    const details = row.querySelector(".process-metric-details");
    if (!gauges || !details) throw new Error("Missing gauges or process statistics");
    expect(gauges.contains(cpu)).toBe(true);
    expect(gauges.contains(memory)).toBe(true);
    expect(details.contains(missing)).toBe(true);
    expect(gauges.compareDocumentPosition(details) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(Array.from(details.querySelectorAll("dt"), (label) => label.textContent)).toEqual([
      "Threads", "Memory", "Uptime", "Disk read", "Disk write",
    ]);
    expect(missing.closest("dd")?.classList.contains("process-metric-readout")).toBe(true);

    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("img", { name: "1.0 MiB" })).toBeTruthy();
    const display = screen.getByRole("img", { name: "120 threads" });
    expect(display.closest("dd")?.classList.contains("process-metric-readout")).toBe(true);
    const digits = Array.from(display.querySelectorAll("[data-digit]"));
    expect(digits.map((digit) => digit.getAttribute("data-digit"))).toEqual(["1", "2", "0"]);
    expect(digits.map((digit) =>
      Array.from(digit.querySelectorAll(".segment-on"), (segment) => segment.getAttribute("data-segment")).join(""),
    )).toEqual(["bc", "abdeg", "abcdef"]);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.getByRole("img", { name: "2.0 MiB" })).toBeTruthy();
    const updated = screen.getByRole("img", { name: "42 threads" });
    expect(Array.from(updated.querySelectorAll("[data-digit]"), (digit) => digit.getAttribute("data-digit"))).toEqual(["4", "2"]);
  });

  it("shows elapsed hours beyond one day", async () => {
    vi.useFakeTimers();
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({
      cpuSeconds: 1, sampledAt: 1, cpuCount: 4, memoryBytes: 512,
      systemMemoryBytes: 1024, threads: 2, uptimeSeconds: 90061,
    })));
    render(<ProcessDashboard manager={manager} responders={[manager]} baseUrl="http://localhost" fetchImpl={fetchImpl} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("img", { name: "25:01:01" })).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(screen.getByRole("img", { name: "25:01:02" })).toBeTruthy();
  });

  it("reports failed metric requests", async () => {
    const fetchImpl = vi.fn(async () => new Response("unavailable", { status: 503 }));
    render(
      <ProcessDashboard
        manager={manager} responders={[manager]} baseUrl="http://localhost"
        fetchImpl={fetchImpl}
      />,
    );
    expect((await screen.findByRole("alert")).textContent).toContain("503");
  });

  it("adds and removes workers as the process scan changes", () => {
    const fetchImpl = vi.fn(async () => new Response("unavailable", { status: 503 }));
    const { rerender } = render(
      <ProcessDashboard manager={manager} responders={[manager]} baseUrl="http://localhost" fetchImpl={fetchImpl} />,
    );
    expect(screen.queryByRole("region", { name: /worker.*8288/i })).toBeNull();
    rerender(
      <ProcessDashboard manager={manager} responders={[manager, worker]} baseUrl="http://localhost" fetchImpl={fetchImpl} />,
    );
    expect(screen.getByRole("region", { name: /worker.*8288/i })).toBeTruthy();
    rerender(
      <ProcessDashboard manager={manager} responders={[manager]} baseUrl="http://localhost" fetchImpl={fetchImpl} />,
    );
    expect(screen.queryByRole("region", { name: /worker.*8288/i })).toBeNull();
  });

  it("shows an unavailable PID for a worker running an older backend", () => {
    const fetchImpl = vi.fn(async () => new Response("unavailable", { status: 503 }));
    const oldWorker: Responder = { ...worker, status: { ...worker.status, pid: undefined } };
    render(
      <ProcessDashboard manager={manager} responders={[manager, oldWorker]} baseUrl="http://localhost" fetchImpl={fetchImpl} />,
    );
    const card = screen.getByRole("region", { name: /worker.*8288/i });
    expect(within(card).getByRole("heading", { name: /PID unavailable/ })).toBeTruthy();
  });

  it("shows each worker's current activity and updates it when the run finishes", () => {
    const fetchImpl = vi.fn(async () => new Response("unavailable", { status: 503 }));
    const run: RunStatus = {
      state: "RUNNING", runType: "SINGLE_TRAINING", sport: "nba",
      correlationId: "run", startedAtMillis: 0, endedAtMillis: null,
      activity: null, progress: null, outcome: null, savedNetworks: null,
      requestBody: null, result: null, estimatedRemainingSeconds: null,
    };
    const active: Responder = { ...worker, status: { ...worker.status, runs: [run] } };
    const { rerender } = render(
      <ProcessDashboard manager={manager} responders={[manager, active]} baseUrl="http://localhost" fetchImpl={fetchImpl} />,
    );
    const card = screen.getByRole("region", { name: /worker.*8288/i });
    expect(within(card).getByText("NBA Training").closest("h3")).toBe(within(card).getByRole("heading", { name: /worker.*8288/i }));
    expect(within(screen.getByRole("region", { name: /manager.*8287/i })).queryByText("NBA Training")).toBeNull();

    const finished: Responder = { ...worker, status: { ...worker.status, runs: [{ ...run, state: "IDLE" }] } };
    rerender(<ProcessDashboard manager={manager} responders={[manager, finished]} baseUrl="http://localhost" fetchImpl={fetchImpl} />);
    expect(within(card).getByText("Idle")).toBeTruthy();
    expect(within(card).queryByText("NBA Training")).toBeNull();
  });
});

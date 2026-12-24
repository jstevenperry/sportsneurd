import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ProcessList } from "@/components/ProcessList";
import { RunTable } from "@/components/RunTable";
import { RunForm } from "@/components/RunForm";
import type { Responder, RunStatus } from "@/lib/types";

const run = (overrides: Partial<RunStatus> = {}): RunStatus => ({
  state: "RUNNING",
  runType: "SINGLE_TRAINING",
  sport: "mlb",
  correlationId: "corr-1",
  startedAtMillis: 1,
  endedAtMillis: null,
  activity: "Training",
  progress: null,
  outcome: null,
  savedNetworks: null,
  requestBody: null,
  result: null,
  estimatedRemainingSeconds: null,
  ...overrides,
});

describe("ProcessList", () => {
  const responders: Responder[] = [
    {
      kind: "sportsneurd",
      port: 8287,
      status: { port: 8287, startedAtMillis: 0, runs: [] },
    },
    { kind: "unknown", port: 8300 },
  ];

  it("lists SportsNeurd processes and unknown responders with their ports", () => {
    render(
      <ProcessList responders={responders} selectedPort={null} onSelect={() => {}} />,
    );

    expect(screen.getByText(/8287/)).toBeTruthy();
    expect(screen.getByText(/SportsNeurd/)).toBeTruthy();
    expect(screen.getByText(/8300/)).toBeTruthy();
    expect(screen.getByText(/unknown/i)).toBeTruthy();
  });

  it("reports the selected port on click", () => {
    const onSelect = vi.fn();
    render(
      <ProcessList responders={responders} selectedPort={null} onSelect={onSelect} />,
    );

    fireEvent.click(screen.getByRole("button", { name: /8300/ }));

    expect(onSelect).toHaveBeenCalledWith(8300);
  });

  it.each([
    ["SINGLE_TRAINING", "Training"],
    ["BATCH_TRAINING", "Training"],
    ["SIMULATION", "Simulation"],
    ["DOWNLOAD", "Data download"],
    ["ODDS_DOWNLOAD", "Odds download"],
  ] as const)("describes an active worker running %s", (runType, description) => {
    const worker: Responder = {
      kind: "sportsneurd",
      port: 8288,
      status: { port: 8288, startedAtMillis: 0, role: "worker", runs: [run({ runType, sport: "nfl" })] },
    };
    render(<ProcessList responders={[worker]} selectedPort={null} onSelect={() => {}} />);

    const button = screen.getByRole("button", { name: /8288/ });
    expect(button.textContent).toContain(description);
    expect(button.textContent).toContain("NFL");
    expect(button.textContent).not.toContain("SportsNeurd");
  });

  it("shows a worker as idle when its runs have finished", () => {
    const worker: Responder = {
      kind: "sportsneurd", port: 8288,
      status: { port: 8288, startedAtMillis: 0, role: "worker", runs: [run({ state: "IDLE" })] },
    };
    render(<ProcessList responders={[worker]} selectedPort={null} onSelect={() => {}} />);
    expect(screen.getByRole("button", { name: /8288.*idle/i })).toBeTruthy();
  });
});

describe("RunTable", () => {
  it.each([
    ["SINGLE_TRAINING", "COMPLETED"],
    ["BATCH_TRAINING", "FAILED"],
    ["SIMULATION", "CANCELLED"],
  ] as const)("shows fixed elapsed time for a finished %s run", (runType, outcome) => {
    render(
      <RunTable
        runs={[run({ runType, outcome, state: "IDLE", startedAtMillis: 1000, endedAtMillis: 3726400 })]}
      />,
    );

    expect(screen.getByText("Elapsed time").nextElementSibling?.textContent).toBe("01:02:05");
  });

  it("updates elapsed time while running and stops at the end time", () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date("2026-01-01T00:00:10Z"));
      const start = Date.now() - 5000;
      const { rerender } = render(<RunTable runs={[run({ startedAtMillis: start })]} />);
      expect(screen.getByText("Elapsed time").nextElementSibling?.textContent).toBe("00:00:05");

      act(() => vi.advanceTimersByTime(2000));
      expect(screen.getByText("Elapsed time").nextElementSibling?.textContent).toBe("00:00:07");

      rerender(
        <RunTable
          runs={[run({ state: "IDLE", outcome: "COMPLETED", startedAtMillis: start, endedAtMillis: start + 6500 })]}
        />,
      );
      act(() => vi.advanceTimersByTime(2000));
      expect(screen.getByText("Elapsed time").nextElementSibling?.textContent).toBe("00:00:06");
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows a dash when a timestamp is unavailable", () => {
    const { rerender } = render(<RunTable runs={[run({ startedAtMillis: null })]} />);
    expect(screen.getByText("Elapsed time").nextElementSibling?.textContent).toBe("—");
    rerender(<RunTable runs={[run({ state: "IDLE", endedAtMillis: null })]} />);
    expect(screen.getByText("Elapsed time").nextElementSibling?.textContent).toBe("—");
  });

  it("shows each run's fields", () => {
    render(
      <RunTable
        runs={[
          run({ outcome: "COMPLETED", state: "IDLE", activity: "Done" }),
        ]}
      />,
    );

    expect(screen.getByText("SINGLE_TRAINING")).toBeTruthy();
    expect(screen.getByText("IDLE")).toBeTruthy();
    expect(screen.getByText("mlb")).toBeTruthy();
    expect(screen.getByText("corr-1")).toBeTruthy();
    expect(screen.getByText("Done")).toBeTruthy();
    expect(screen.getByText("COMPLETED")).toBeTruthy();
  });

  it("renders a progress bar when progress is known", () => {
    render(
      <RunTable
        runs={[run({ progress: { current: 3, total: 10, percent: 30 } })]}
      />,
    );

    const bar = screen.getByRole("progressbar");
    expect(bar.getAttribute("aria-valuenow")).toBe("30");
    expect(screen.getByText("3 / 10")).toBeTruthy();
  });

  it("does not show the ACTIVITY field for an odds download run", () => {
    render(<RunTable runs={[run({ runType: "ODDS_DOWNLOAD", sport: "NBA", activity: null })]} />);

    expect(screen.queryByText("Activity")).toBeNull();
  });

  it("shows the result text under Messages for an odds download run", () => {
    render(
      <RunTable
        runs={[run({ runType: "ODDS_DOWNLOAD", sport: "NBA", activity: null, result: "Odds file already exists: TheOddsAPI_20261222.json." })]}
      />,
    );

    expect(screen.getByText("Messages")).toBeTruthy();
    expect(screen.getByText("Odds file already exists: TheOddsAPI_20261222.json.")).toBeTruthy();
  });

  it("shows N/A when progress is null", () => {
    render(<RunTable runs={[run({ progress: null })]} />);

    expect(screen.getByText("N/A")).toBeTruthy();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("shows estimated time remaining next to progress for a running batch and keeps the correlation ID", () => {
    render(
      <RunTable
        runs={[
          run({
            runType: "BATCH_TRAINING",
            correlationId: "batch-uuid",
            progress: { current: 3, total: 10, percent: 30 },
            estimatedRemainingSeconds: 3725.4,
          }),
        ]}
      />,
    );

    expect(screen.getByText(/01:02:05 remaining/)).toBeTruthy();
    expect(screen.getByText("batch-uuid")).toBeTruthy();
    expect(screen.queryByText("Est. time to completion")).toBeNull();
  });

  it("shows Calculating next to progress while a batch has too little data for an estimate", () => {
    render(
      <RunTable
        runs={[run({ runType: "BATCH_TRAINING", estimatedRemainingSeconds: null })]}
      />,
    );

    expect(screen.getByText(/Calculating…/)).toBeTruthy();
  });

  it("keeps finished runs in the list", () => {
    render(
      <RunTable
        runs={[
          run({ correlationId: "running-1" }),
          run({ correlationId: "done-1", state: "IDLE", outcome: "FAILED" }),
        ]}
      />,
    );

    expect(screen.getByText("running-1")).toBeTruthy();
    expect(screen.getByText("done-1")).toBeTruthy();
    expect(screen.getByText("FAILED")).toBeTruthy();
  });
});

const fields = [
  {
    name: "years_to_train",
    alias: "yearsToTrainNetwork",
    type: "array",
    required: true,
    default: null,
    choices: null,
  },
  {
    name: "years_to_evaluate",
    alias: "yearsToEvaluateNetwork",
    type: "array",
    required: true,
    default: [2021],
    choices: null,
  },
  {
    name: "max_epochs",
    alias: "maxNumberOfTrainingEpochs",
    type: "integer",
    required: false,
    default: 500,
    choices: null,
  },
  {
    name: "normalizer",
    alias: "normalizer",
    type: "string",
    required: false,
    default: "MIN_MAX",
    choices: ["MIN_MAX", "NONE"],
  },
  {
    name: "tournament_year",
    alias: "tournamentYear",
    type: "integer",
    required: true,
    default: null,
    choices: null,
  },
];

function fakeBackend(startResponse: () => Response) {
  return vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(
    async (url) => {
      if (url.endsWith("/networks/metadata")) {
        return new Response(JSON.stringify({ fields }), { status: 200 });
      }
      if (url.endsWith("/trainingYears")) {
        return new Response(JSON.stringify([2019, 2020, 2021]), { status: 200 });
      }
      if (url.endsWith("/tournamentYears")) {
        return new Response(
          JSON.stringify([2024]),
          { status: 200 },
        );
      }
      return startResponse();
    },
  );
}

function renderForm(
  fetchImpl: ReturnType<typeof fakeBackend>,
  findTargetPort: () => number | null = () => 8287,
) {
  return render(
    <RunForm
      baseUrl="http://localhost"
      metadataPort={8287}
      sports={["mlb"]}
      acquireTarget={async () => {
        const port = findTargetPort();
        return port === null ? null : { port, renew: async () => {}, release: async () => {} };
      }}
      fetchImpl={fetchImpl}
    />,
  );
}

function postCalls(fetchImpl: ReturnType<typeof fakeBackend>) {
  return fetchImpl.mock.calls.filter(
    ([, init]) => (init as RequestInit | undefined)?.method === "POST",
  );
}

describe("RunForm", () => {
  it.each([
    ["SINGLE_TRAINING", "mlb/networks", 200],
    ["BATCH_TRAINING", "mlb/networks/batch", 202],
    ["SIMULATION", "mlb/simulations", 200],
    ["DOWNLOAD", "admin/downloads?sport=mlb&season=ALL", 202],
  ])("starts %s on an acquired worker", async (type, route, status) => {
    const fetchImpl = fakeBackend(() => new Response(JSON.stringify({ jobId: "job-1" }), { status }));
    const release = vi.fn(async () => {});
    render(
      <RunForm baseUrl="http://localhost" metadataPort={8287} sports={["mlb"]}
        acquireTarget={async () => ({ port: 8295, leaseId: "lease-1", renew: async () => {}, release })} fetchImpl={fetchImpl} />,
    );
    await screen.findByRole("group", { name: /yearsToTrainNetwork/ });
    fireEvent.change(screen.getByLabelText("Run type"), { target: { value: type } });
    if (type === "SINGLE_TRAINING" || type === "BATCH_TRAINING") {
      fireEvent.click(within(screen.getByRole("group", { name: /yearsToTrainNetwork/ })).getByLabelText("2019"));
    } else if (type === "SIMULATION") {
      fireEvent.change(screen.getByLabelText(/tournamentYear/), { target: { value: "2024" } });
    } else if (type === "DOWNLOAD") {
      fireEvent.click(within(screen.getByRole("group", { name: /Seasons/ })).getByLabelText("ALL"));
    }
    fireEvent.click(screen.getByRole("button", { name: /start run/i }));

    await waitFor(() => expect(release).toHaveBeenCalledOnce());
    const request = postCalls(fetchImpl).find(([url]) => url === `http://localhost:8295/${route}`);
    expect(request).toBeDefined();
    expect(request?.[1]?.headers).toHaveProperty("X-Worker-Lease", "lease-1");
    if (type === "SIMULATION") expect(JSON.parse(String(request?.[1]?.body))).toEqual({ tournamentYear: 2024 });
    if (type === "DOWNLOAD") expect(await screen.findByText("Download started (job job-1).")).toBeTruthy();
  });

  it("starts an odds download on an acquired worker and releases it", async () => {
    const fetchImpl = fakeBackend(() => new Response(JSON.stringify({ message: "Saved odds." }), { status: 200 }));
    const release = vi.fn(async () => {});
    const acquireTarget = vi.fn(async () => ({ port: 8295, leaseId: "lease-1", renew: async () => {}, release }));
    render(
      <RunForm baseUrl="http://localhost" metadataPort={8287} sports={["mlb"]}
        acquireTarget={acquireTarget} fetchImpl={fetchImpl} />,
    );
    fireEvent.change(screen.getByLabelText("Run type"), { target: { value: "ODDS_DOWNLOAD" } });
    fireEvent.click(screen.getByRole("button", { name: "Start run" }));

    expect(await screen.findByText("Saved odds.")).toBeTruthy();
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8295/admin/odds/downloads?sport=mlb",
      { method: "POST", headers: { "X-Worker-Lease": "lease-1" } },
    );
    expect(release).toHaveBeenCalledOnce();
  });

  it("keeps the run result and reports a failed worker release", async () => {
    const fetchImpl = fakeBackend(() => new Response(JSON.stringify({ message: "Saved odds." }), { status: 200 }));
    render(
      <RunForm baseUrl="http://localhost" metadataPort={8287} sports={["mlb"]}
        acquireTarget={async () => ({ port: 8295, renew: async () => {}, release: async () => { throw new Error("manager unavailable"); } })}
        fetchImpl={fetchImpl} />,
    );
    fireEvent.change(screen.getByLabelText("Run type"), { target: { value: "ODDS_DOWNLOAD" } });
    fireEvent.click(screen.getByRole("button", { name: "Start run" }));

    expect(await screen.findByText("Saved odds.")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain("manager unavailable");
  });

  it("does not start a run after losing its worker lease", async () => {
    const fetchImpl = fakeBackend(() => new Response("{}", { status: 200 }));
    const release = vi.fn(async () => {});
    render(
      <RunForm baseUrl="http://localhost" metadataPort={8287} sports={["mlb"]}
        acquireTarget={async () => ({
          port: 8295, leaseId: "lease-1", release,
          renew: async () => { throw new Error("lease expired"); },
        })}
        fetchImpl={fetchImpl} />,
    );
    fireEvent.change(screen.getByLabelText("Run type"), { target: { value: "ODDS_DOWNLOAD" } });
    fireEvent.click(screen.getByRole("button", { name: "Start run" }));

    expect((await screen.findByRole("alert")).textContent).toContain("lease expired");
    expect(postCalls(fetchImpl)).toHaveLength(0);
    expect(release).toHaveBeenCalledOnce();
  });

  it("labels the season download and offers an odds download with a sport selector only", async () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));
    const runType = screen.getByLabelText("Run type");
    expect(within(runType).getByRole("option", { name: "Download Season Data" })).toBeTruthy();

    fireEvent.change(runType, { target: { value: "ODDS_DOWNLOAD" } });

    expect(screen.queryByRole("group", { name: /Seasons/ })).toBeNull();
    expect(screen.getByLabelText("Sport")).toBeTruthy();
  });

  it("starts an odds download for the selected sport", async () => {
    const fetchImpl = fakeBackend(
      () =>
        new Response(
          JSON.stringify({ jobId: "j", sport: "mlb", outcome: "COMPLETED", message: "Saved odds." }),
          { status: 200 },
        ),
    );
    renderForm(fetchImpl);
    fireEvent.change(screen.getByLabelText("Run type"), {
      target: { value: "ODDS_DOWNLOAD" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Start run" }));

    expect(await screen.findByText("Saved odds.")).toBeTruthy();
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8287/admin/odds/downloads?sport=mlb",
      { method: "POST" },
    );
  });

  it("has no season type checkboxes for downloads", () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));
    fireEvent.change(screen.getByLabelText("Run type"), {
      target: { value: "DOWNLOAD" },
    });

    expect(screen.queryByRole("group", { name: /Season type/ })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Regular season (2)" })).toBeNull();
  });

  it("has no per-field use checkboxes", async () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));
    fireEvent.click(await screen.findByRole("button", { name: /display optional fields/i }));
    await screen.findByText("maxNumberOfTrainingEpochs");

    expect(screen.queryAllByRole("checkbox", { name: /^Use / })).toHaveLength(0);
  });

  it("hides optional fields by default and toggles them with DISPLAY OPTIONAL FIELDS", async () => {
    const fetchImpl = fakeBackend(() => new Response("{}", { status: 200 }));
    renderForm(fetchImpl);
    await screen.findByRole("group", { name: /yearsToTrainNetwork/ });
    expect(screen.queryByText("maxNumberOfTrainingEpochs")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /display optional fields/i }));
    expect(await screen.findByText("maxNumberOfTrainingEpochs")).toBeTruthy();
    expect(screen.getByRole("button", { name: /display only required fields/i })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /display only required fields/i }));
    expect(screen.queryByText("maxNumberOfTrainingEpochs")).toBeNull();
  });

  it("shows the toggle state on DISPLAY OPTIONAL FIELDS and SELECT ALL", async () => {
    renderForm(fakeBackend(() => new Response("{}", { status: 200 })));
    const group = await screen.findByRole("group", { name: /yearsToTrainNetwork/ });
    const selectAll = within(group).getByRole("button", { name: "SELECT ALL" });
    expect(selectAll.getAttribute("data-active")).toBe("false");

    fireEvent.click(selectAll);
    expect(
      within(group).getByRole("button", { name: "UNSELECT ALL" }).getAttribute("data-active"),
    ).toBe("true");

    const toggle = screen.getByRole("button", { name: /display optional fields/i });
    expect(toggle.getAttribute("data-active")).toBe("false");
    fireEvent.click(toggle);
    expect(
      screen.getByRole("button", { name: /display only required fields/i }).getAttribute("data-active"),
    ).toBe("true");
  });

  it("keeps SELECT ALL outside the YEARSTOTRAINNETWORK label", async () => {
    renderForm(fakeBackend(() => new Response("{}", { status: 200 })));
    const group = await screen.findByRole("group", { name: /yearsToTrainNetwork/ });
    expect(within(group).getByText(/^yearsToTrainNetwork/).closest("button")).toBeNull();
    expect(within(group).getByRole("button", { name: "SELECT ALL" })).toBeTruthy();
  });

  it("places the toggle button below the YEARSTOEVALUATENETWORK checkboxes", async () => {
    renderForm(fakeBackend(() => new Response("{}", { status: 200 })));
    const group = await screen.findByRole("group", { name: /yearsToEvaluateNetwork/ });
    const toggle = within(group).getByRole("button", { name: /display optional fields/i });
    expect(toggle).toBeTruthy();
    expect(toggle.parentElement?.querySelector("button[type='submit']")).toBeTruthy();
  });

  it("prefills fields that have defaults", async () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));
    fireEvent.click(await screen.findByRole("button", { name: /display optional fields/i }));

    expect(
      ((await screen.findByLabelText("maxNumberOfTrainingEpochs")) as HTMLInputElement)
        .value,
    ).toBe("500");
  });

  it("renders fields with choices as a dropdown preselected to the default", async () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));
    fireEvent.click(await screen.findByRole("button", { name: /display optional fields/i }));
    const select = (await screen.findByLabelText("normalizer")) as HTMLSelectElement;
    expect(select.tagName).toBe("SELECT");
    expect(select.value).toBe("MIN_MAX");
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "(not set)",
      "MIN_MAX",
      "NONE",
    ]);
  });

  it("lists valid training years as checkboxes for each year field", async () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));

    const trainGroup = await screen.findByRole("group", {
      name: /yearsToTrainNetwork/,
    });
    expect(within(trainGroup).getAllByRole("checkbox")).toHaveLength(3);
    const evalGroup = screen.getByRole("group", { name: /yearsToEvaluateNetwork/ });
    expect(
      (within(evalGroup).getByLabelText("2021") as HTMLInputElement).checked,
    ).toBe(true);
  });

  it("SELECT ALL checks every training year and clears the evaluation years", async () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));
    const trainGroup = await screen.findByRole("group", {
      name: /yearsToTrainNetwork/,
    });
    const evalGroup = screen.getByRole("group", { name: /yearsToEvaluateNetwork/ });

    fireEvent.click(within(trainGroup).getByRole("button", { name: "SELECT ALL" }));

    const trainBoxes = within(trainGroup).getAllByRole("checkbox") as HTMLInputElement[];
    expect(trainBoxes.every((box) => box.checked)).toBe(true);
    const evalBoxes = within(evalGroup).getAllByRole("checkbox") as HTMLInputElement[];
    expect(evalBoxes.every((box) => !box.checked)).toBe(true);
  });

  it("SELECT ALL toggles to UNSELECT ALL and clears the training years", async () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));
    const trainGroup = await screen.findByRole("group", {
      name: /yearsToTrainNetwork/,
    });

    fireEvent.click(within(trainGroup).getByRole("button", { name: "SELECT ALL" }));
    fireEvent.click(within(trainGroup).getByRole("button", { name: "UNSELECT ALL" }));

    const trainBoxes = within(trainGroup).getAllByRole("checkbox") as HTMLInputElement[];
    expect(trainBoxes.every((box) => !box.checked)).toBe(true);
    expect(within(trainGroup).getByRole("button", { name: "SELECT ALL" })).toBeTruthy();
  });

  it("un-selects a year from the other list when it is selected", async () => {
    renderForm(fakeBackend(() => new Response("", { status: 200 })));
    const trainGroup = await screen.findByRole("group", {
      name: /yearsToTrainNetwork/ ,
    });
    const evalGroup = screen.getByRole("group", { name: /yearsToEvaluateNetwork/  });

    fireEvent.click(within(trainGroup).getByLabelText("2021"));

    expect(
      (within(trainGroup).getByLabelText("2021") as HTMLInputElement).checked,
    ).toBe(true);
    expect(
      (within(evalGroup).getByLabelText("2021") as HTMLInputElement).checked,
    ).toBe(false);
  });

  it("blocks submission when a required field is blank", async () => {
    const fetchImpl = fakeBackend(() => new Response("", { status: 200 }));
    renderForm(fetchImpl);
    await screen.findByRole("group", { name: /yearsToTrainNetwork/  });

    fireEvent.click(screen.getByRole("button", { name: /start run/i }));

    expect(await screen.findByText(/yearsToTrainNetwork is required/)).toBeTruthy();
    expect(postCalls(fetchImpl)).toHaveLength(0);
  });

  it("posts prefilled defaults and selected years, and shows success", async () => {
    const fetchImpl = fakeBackend(() => new Response("{}", { status: 200 }));
    renderForm(fetchImpl);
    const trainGroup = await screen.findByRole("group", {
      name: /yearsToTrainNetwork/ ,
    });
    fireEvent.click(within(trainGroup).getByLabelText("2019"));

    fireEvent.click(screen.getByRole("button", { name: /start run/i }));

    expect(await screen.findByText(/Run started/)).toBeTruthy();
    const [url, init] = postCalls(fetchImpl)[0];
    expect(url).toBe("http://localhost:8287/mlb/networks");
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      yearsToTrainNetwork: ["2019"],
      yearsToEvaluateNetwork: ["2021"],
      maxNumberOfTrainingEpochs: 500,
      normalizer: "MIN_MAX",
    });
  });

  it("posts to the idle port returned when the run is submitted", async () => {
    const fetchImpl = fakeBackend(() => new Response("{}", { status: 200 }));
    const findTargetPort = vi.fn(() => 8290);
    renderForm(fetchImpl, findTargetPort);
    const trainGroup = await screen.findByRole("group", { name: /yearsToTrainNetwork/ });
    fireEvent.click(within(trainGroup).getByLabelText("2019"));

    fireEvent.click(screen.getByRole("button", { name: /start run/i }));

    expect(await screen.findByText(/Run started/)).toBeTruthy();
    expect(findTargetPort).toHaveBeenCalled();
    expect(postCalls(fetchImpl)[0][0]).toBe("http://localhost:8290/mlb/networks");
  });

  it("shows an error and starts nothing when no idle process is available", async () => {
    const fetchImpl = fakeBackend(() => new Response("{}", { status: 200 }));
    renderForm(fetchImpl, () => null);
    const trainGroup = await screen.findByRole("group", { name: /yearsToTrainNetwork/ });
    fireEvent.click(within(trainGroup).getByLabelText("2019"));

    fireEvent.click(screen.getByRole("button", { name: /start run/i }));

    expect(await screen.findByText(/No idle SportsNeurd process/)).toBeTruthy();
    expect(postCalls(fetchImpl)).toHaveLength(0);
  });

  it("shows the server error message and details", async () => {
    const fetchImpl = fakeBackend(
      () =>
        new Response(
          JSON.stringify({
            code: "BAD",
            message: "Invalid request",
            correlationId: "c-9",
            details: ["first problem", "second problem"],
          }),
          { status: 400 },
        ),
    );
    renderForm(fetchImpl);
    const trainGroup = await screen.findByRole("group", {
      name: /yearsToTrainNetwork/ ,
    });
    fireEvent.click(within(trainGroup).getByLabelText("2020"));

    fireEvent.click(screen.getByRole("button", { name: /start run/i }));

    expect(await screen.findByText(/Invalid request/)).toBeTruthy();
    expect(screen.getByText("first problem")).toBeTruthy();
    expect(screen.getByText("second problem")).toBeTruthy();
  });
});

describe("RunTable download runs", () => {
  const download = (overrides: Partial<RunStatus> = {}) =>
    run({
      runType: "DOWNLOAD",
      state: "RUNNING",
      sport: "nfl",
      correlationId: "job-1",
      ...overrides,
    });

  it("starts the download ETA countdown when the total becomes known, not at mount", () => {
    vi.useFakeTimers();
    try {
      const { rerender } = render(
        <RunTable
          runs={[download({ progress: null })]}
          baseUrl="http://localhost"
          port={8287}
        />,
      );
      expect(screen.getByText(/Calculating…/)).toBeTruthy();

      act(() => {
        vi.advanceTimersByTime(20000);
      });
      rerender(
        <RunTable
          runs={[download({ progress: { current: 0, total: 10, percent: 0 } })]}
          baseUrl="http://localhost"
          port={8287}
        />,
      );
      expect(screen.getByText(/00:02:45 remaining/)).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("enables Cancel for a running download", () => {
    render(
      <RunTable runs={[download()]} baseUrl="http://localhost" port={8287} />,
    );

    const cancel = screen.getByRole("button", { name: "Cancel current run" });
    expect((cancel as HTMLButtonElement).disabled).toBe(false);
  });

  it("shows the final message in the collapsed messages panel", () => {
    render(
      <RunTable
        runs={[
          download({
            state: "IDLE",
            outcome: "COMPLETED",
            result: "Downloaded 32 teams for 2008",
          }),
        ]}
        baseUrl="http://localhost"
        port={8287}
      />,
    );

    expect(screen.getByText("Messages")).toBeTruthy();
    expect(screen.getByText("Downloaded 32 teams for 2008")).toBeTruthy();
  });

  it("shows the request metadata values without season type labels", () => {
    render(
      <RunTable
        runs={[
          download({
            state: "IDLE",
            outcome: "COMPLETED",
            requestBody: { seasons: [2008] },
          }),
        ]}
        baseUrl="http://localhost"
        port={8287}
      />,
    );

    expect(screen.getByText("[2008]")).toBeTruthy();
  });

  it("counts the download ETA down each second and resets when progress changes", () => {
    vi.useFakeTimers();
    try {
      const { rerender } = render(
        <RunTable
          runs={[download({ progress: { current: 2, total: 10, percent: 20 } })]}
          baseUrl="http://localhost"
          port={8287}
        />,
      );
      expect(screen.getByText(/00:02:15 remaining/)).toBeTruthy();

      act(() => {
        vi.advanceTimersByTime(5000);
      });
      expect(screen.getByText(/00:02:10 remaining/)).toBeTruthy();

      rerender(
        <RunTable
          runs={[download({ progress: { current: 3, total: 10, percent: 30 } })]}
          baseUrl="http://localhost"
          port={8287}
        />,
      );
      expect(screen.getByText(/00:02:00 remaining/)).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("RunTable saved networks and run again", () => {
  const body = { sport: "mlb", numberOfBatchIterations: 3 };
  const batch = (overrides: Partial<RunStatus> = {}) =>
    run({
      runType: "BATCH_TRAINING",
      state: "IDLE",
      outcome: "COMPLETED",
      savedNetworks: 2,
      requestBody: body,
      ...overrides,
    });

  it("shows the completed-at timestamp only for finished runs", () => {
    const { rerender } = render(<RunTable runs={[run({ endedAtMillis: null })]} />);
    expect(screen.queryByText("Completed at")).toBeNull();

    const endedAt = 1_700_000_000_000;
    rerender(<RunTable runs={[run({ state: "IDLE", endedAtMillis: endedAt })]} />);
    expect(screen.getByText("Completed at")).toBeTruthy();
    expect(screen.getByText(new Date(endedAt).toLocaleString())).toBeTruthy();
  });

  it("lists the most recently started run first", () => {
    const { container } = render(
      <RunTable
        runs={[
          run({ correlationId: "older", startedAtMillis: 100 }),
          run({ correlationId: "newer", startedAtMillis: 200 }),
        ]}
      />,
    );

    const ids = Array.from(container.querySelectorAll(".id-cell")).map(
      (cell) => cell.textContent,
    );
    expect(ids).toEqual(["newer", "older"]);
  });

  it("shows the batch request body as an expanded, read-only key/value list", () => {
    render(<RunTable runs={[batch()]} />);

    const list = screen.getByLabelText("Request metadata");
    expect(list.tagName).toBe("DL");
    expect(within(list).getByText("sport")).toBeTruthy();
    expect(within(list).getByText("mlb")).toBeTruthy();
    expect(within(list).getByText("numberOfBatchIterations")).toBeTruthy();
    expect(within(list).getByText("3")).toBeTruthy();
    expect(list.closest("details")?.open).toBe(true);
    expect(list.querySelector("input, textarea")).toBeNull();
  });

  it("shows the saved network count", () => {
    render(<RunTable runs={[batch()]} />);

    expect(screen.getByText("Saved networks")).toBeTruthy();
    expect(screen.getByText("2")).toBeTruthy();
  });

  it("groups RUN TYPE, STATE, SPORT, and ACTIVITY on one line, and ELAPSED TIME, SAVED NETWORKS, and OUTCOME on another", () => {
    render(<RunTable runs={[batch()]} />);

    const first = screen.getByText("Run type").closest(".run-group");
    expect(first).not.toBeNull();
    expect(first?.textContent).toContain("State");
    expect(first?.textContent).toContain("Sport");
    expect(first?.textContent).toContain("Activity");
    const second = screen.getByText("Elapsed time").closest(".run-group");
    expect(second).not.toBe(first);
    const text = second?.textContent ?? "";
    expect(text.indexOf("Elapsed time")).toBeLessThan(text.indexOf("Saved networks"));
    expect(text.indexOf("Saved networks")).toBeLessThan(text.indexOf("Outcome"));
  });

  it("hides the OUTCOME field until an outcome is known", () => {
    render(<RunTable runs={[run({ state: "RUNNING", outcome: null })]} />);

    expect(screen.queryByText("Outcome")).toBeNull();
  });

  it("shows request metadata and data locations for a simulation run", () => {
    render(
      <RunTable
        runs={[
          run({
            runType: "SIMULATION",
            requestBody: { tournamentYear: 2025, networkCount: 3 },
            dataLocations: ["resources/NCAABB/data"],
          }),
        ]}
      />,
    );

    const metadata = screen.getByLabelText("Request metadata");
    expect(within(metadata).getByText("tournamentYear")).toBeTruthy();
    expect(within(metadata).getByText("networkCount")).toBeTruthy();
    const locations = screen.getByLabelText("Data locations");
    expect(within(locations).getByText("resources/NCAABB/data")).toBeTruthy();
  });

  it("posts the same batch body to the batch endpoint on Run again", async () => {
    const fetchImpl = vi.fn(
      async () => new Response("{}", { status: 202 }),
    );
    render(
      <RunTable
        runs={[batch()]}
        baseUrl="http://localhost"
        port={8287}
        fetchImpl={fetchImpl}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Run again" }));

    await screen.findByText("Batch started (HTTP 202).");
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8287/mlb/networks/batch",
      expect.objectContaining({ method: "POST", body: JSON.stringify(body) }),
    );
  });

  it("omits Run again for non-batch runs", () => {
    render(
      <RunTable
        runs={[run({ state: "IDLE", outcome: "COMPLETED" })]}
        baseUrl="http://localhost"
        port={8287}
      />,
    );

    expect(screen.queryByRole("button", { name: "Run again" })).toBeNull();
  });

  it("disables Run again while another run is active", () => {
    render(
      <RunTable
        runs={[batch(), run({ correlationId: "active-1", state: "RUNNING" })]}
        baseUrl="http://localhost"
        port={8287}
      />,
    );

    const button = screen.getByRole("button", { name: "Run again" });
    expect((button as HTMLButtonElement).disabled).toBe(true);
  });

  it("enables Cancel only for an active batch run", () => {
    render(
      <RunTable
        runs={[batch({ state: "RUNNING" })]}
        baseUrl="http://localhost"
        port={8287}
      />,
    );

    const cancel = screen.getByRole("button", { name: "Cancel current run" });
    expect((cancel as HTMLButtonElement).disabled).toBe(false);
  });

  it("disables Cancel for a single training run", () => {
    render(
      <RunTable
        runs={[run({ state: "RUNNING", runType: "SINGLE_TRAINING" })]}
        baseUrl="http://localhost"
        port={8287}
      />,
    );

    const cancel = screen.getByRole("button", { name: "Cancel current run" });
    expect((cancel as HTMLButtonElement).disabled).toBe(true);
  });

  it("disables Cancel for a completed batch run", () => {
    render(
      <RunTable
        runs={[batch({ state: "IDLE" })]}
        baseUrl="http://localhost"
        port={8287}
      />,
    );

    const cancel = screen.getByRole("button", { name: "Cancel current run" });
    expect((cancel as HTMLButtonElement).disabled).toBe(true);
  });
});

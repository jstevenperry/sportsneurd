import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AdminView } from "@/components/AdminView";

const rows = [
  {
    key: "SPORTSNEURD_PORT_START",
    value: "8287",
    source: "default",
    secret: false,
    restartRequired: true,
  },
  {
    key: "SPORTSNEURD_ODDS_SCHEDULE_SPORTS",
    value: "NBA, NFL",
    source: "environment",
    secret: false,
    restartRequired: false,
  },
  {
    key: "BALLDONTLIE_API_TOKEN",
    value: "",
    source: null,
    secret: true,
    restartRequired: false,
  },
];

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AdminView", () => {
  it("shows each setting in aligned columns with a restart note", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { settings: rows }));

    render(<AdminView baseUrl="http://localhost" port={8290} fetchImpl={fetchImpl} />);

    expect(await screen.findByText("SPORTSNEURD_PORT_START")).toBeTruthy();
    expect(screen.getByRole("table")).toBeTruthy();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Setting",
      "Value",
    ]);
    expect(screen.getByText("SPORTSNEURD_PORT_START").className).toContain("pill-label");
    expect(document.querySelector("section.admin-view")).not.toBeNull();
    expect(screen.queryByText("Source")).toBeNull();
    expect(screen.getAllByText("Restart required")).toHaveLength(1);
    expect(screen.getByText("Restart required").getAttribute("title")).toContain(
      "keeps using its current value until it is restarted",
    );
  });

  it("explains each setting name in a tooltip", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { settings: rows }));

    render(<AdminView baseUrl="http://localhost" port={8290} fetchImpl={fetchImpl} />);

    await screen.findByText("SPORTSNEURD_PORT_START");
    expect(screen.getByText("SPORTSNEURD_PORT_START").getAttribute("title")).toContain(
      "First port",
    );
  });

  it("shows secret values as visible text", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { settings: rows }));

    render(<AdminView baseUrl="http://localhost" port={8290} fetchImpl={fetchImpl} />);

    await screen.findByText("BALLDONTLIE_API_TOKEN");
    const input = screen.getByLabelText("BALLDONTLIE_API_TOKEN") as HTMLInputElement;
    expect(input.type).toBe("text");
  });

  it("enables one Save button only when a value has changed", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { settings: rows }));

    render(<AdminView baseUrl="http://localhost" port={8290} fetchImpl={fetchImpl} />);

    await screen.findByText("SPORTSNEURD_PORT_START");
    const save = screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect(screen.getAllByRole("button")).toHaveLength(1);

    fireEvent.change(screen.getByLabelText("SPORTSNEURD_PORT_START"), {
      target: { value: "8300" },
    });
    expect(save.disabled).toBe(false);
  });

  it("saves every changed value with one click", async () => {
    const savedPort = { ...rows[0], value: "8300", source: "database" };
    const savedToken = { ...rows[2], value: "new-token", source: "database" };
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method !== "PUT") return jsonResponse(200, { settings: rows });
      return jsonResponse(200, {
        setting: url.endsWith("SPORTSNEURD_PORT_START") ? savedPort : savedToken,
      });
    });

    render(<AdminView baseUrl="http://localhost" port={8290} fetchImpl={fetchImpl} />);

    await screen.findByText("SPORTSNEURD_PORT_START");
    fireEvent.change(screen.getByLabelText("SPORTSNEURD_PORT_START"), {
      target: { value: "8300" },
    });
    fireEvent.change(screen.getByLabelText("BALLDONTLIE_API_TOKEN"), {
      target: { value: "new-token" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Save changes" })).toHaveProperty("disabled", true),
    );
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8290/admin/settings/SPORTSNEURD_PORT_START",
      expect.objectContaining({ method: "PUT" }),
    );
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8290/admin/settings/BALLDONTLIE_API_TOKEN",
      expect.objectContaining({ method: "PUT" }),
    );
  });

  it("shows the backend message when a save is rejected", async () => {
    const fetchImpl = vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === "PUT"
        ? jsonResponse(422, { code: "invalid_setting", message: "bad port" })
        : jsonResponse(200, { settings: rows }),
    );

    render(<AdminView baseUrl="http://localhost" port={8290} fetchImpl={fetchImpl} />);

    await screen.findByText("SPORTSNEURD_PORT_START");
    fireEvent.change(screen.getByLabelText("SPORTSNEURD_PORT_START"), {
      target: { value: "99999" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("bad port")).toBeTruthy();
  });

  it("explains that no manager is running when the port is missing", () => {
    const fetchImpl = vi.fn();

    render(<AdminView baseUrl="http://localhost" port={null} fetchImpl={fetchImpl} />);

    expect(screen.getByText("No SportsNeurd manager is running.")).toBeTruthy();
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

import { describe, expect, it, vi } from "vitest";
import { fetchSettings, saveSetting } from "@/lib/settings-client";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const row = {
  key: "SPORTSNEURD_PORT_START",
  value: "8287",
  source: "default",
  secret: false,
  restartRequired: true,
};

describe("fetchSettings", () => {
  it("requests the settings list from the manager port", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { settings: [row] }));

    const rows = await fetchSettings({
      baseUrl: "http://localhost",
      port: 8290,
      fetchImpl,
    });

    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8290/admin/settings",
      expect.objectContaining({ method: "GET" }),
    );
    expect(rows).toEqual([row]);
  });
});

describe("saveSetting", () => {
  it("puts the new value and returns the updated row", async () => {
    const updated = { ...row, value: "8300", source: "database" };
    const fetchImpl = vi.fn(async () => jsonResponse(200, { setting: updated }));

    const result = await saveSetting({
      baseUrl: "http://localhost",
      port: 8290,
      key: row.key,
      value: "8300",
      fetchImpl,
    });

    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8290/admin/settings/SPORTSNEURD_PORT_START",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ value: "8300" }),
      }),
    );
    expect(result).toEqual(updated);
  });

  it("surfaces the backend message when the value is rejected", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(422, { code: "invalid_setting", message: "port_end must be >= port_start" }),
    );

    await expect(
      saveSetting({
        baseUrl: "http://localhost",
        port: 8290,
        key: row.key,
        value: "9999",
        fetchImpl,
      }),
    ).rejects.toThrow("port_end must be >= port_start");
  });
});

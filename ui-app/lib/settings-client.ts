import type { FetchLike } from "@/lib/types";

export type SettingSource = "environment" | "database" | "default";

export interface AdminSettingRow {
  key: string;
  value: string;
  source: SettingSource | null;
  secret: boolean;
  restartRequired: boolean;
}

interface SettingsRequest {
  baseUrl: string;
  port: number;
  fetchImpl?: FetchLike;
}

export async function fetchSettings({
  baseUrl,
  port,
  fetchImpl = fetch,
}: SettingsRequest): Promise<AdminSettingRow[]> {
  const body = await request(fetchImpl, `${baseUrl}:${port}/admin/settings`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  return (body as { settings: AdminSettingRow[] }).settings;
}

interface SaveSettingRequest extends SettingsRequest {
  key: string;
  value: string;
}

export async function saveSetting({
  baseUrl,
  port,
  key,
  value,
  fetchImpl = fetch,
}: SaveSettingRequest): Promise<AdminSettingRow> {
  const body = await request(fetchImpl, `${baseUrl}:${port}/admin/settings/${key}`, {
    method: "PUT",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ value }),
  });
  return (body as { setting: AdminSettingRow }).setting;
}

export async function request(fetchImpl: FetchLike, url: string, init: RequestInit): Promise<unknown> {
  let response: Response;
  try {
    response = await fetchImpl(url, init);
  } catch {
    throw new Error("Could not reach SportsNeurd manager.");
  }
  if (!response.ok) {
    throw new Error(await errorMessage(response));
  }
  return response.json();
}

async function errorMessage(response: Response): Promise<string> {
  const fallback = `Request failed with status ${response.status}.`;
  try {
    const body = (await response.json()) as { message?: unknown };
    return typeof body.message === "string" ? body.message : fallback;
  } catch {
    return fallback;
  }
}

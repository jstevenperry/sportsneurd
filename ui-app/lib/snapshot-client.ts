import type { FetchLike } from "@/lib/types";

export type PredictionsSnapshotResult =
  | { ok: true; message: string }
  | { ok: false; message: string };

export async function startPredictionsSnapshot(
  baseUrl: string,
  port: number,
  sport: string,
  fetchImpl: FetchLike = fetch,
  leaseId?: string,
): Promise<PredictionsSnapshotResult> {
  const params = new URLSearchParams({ sport });
  let response: Response;
  try {
    response = await fetchImpl(`${baseUrl}:${port}/admin/predictions/snapshot?${params}`, {
      method: "POST",
      ...(leaseId ? { headers: { "X-Worker-Lease": leaseId } } : {}),
    });
  } catch {
    return { ok: false, message: `Could not reach SportsNeurd on port ${port}.` };
  }
  const body: unknown = await response.json().catch(() => null);
  if (response.status === 202) {
    return {
      ok: true,
      message: `Predictions snapshot started for ${sport.toUpperCase()}. The file is written to cloudflare-pages/public/predictions when it finishes.`,
    };
  }
  const message =
    isRecord(body) && typeof body.message === "string"
      ? body.message
      : `Predictions snapshot failed with status ${response.status}.`;
  return { ok: false, message };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

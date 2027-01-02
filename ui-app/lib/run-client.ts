import type { RunType } from "@/lib/types";

type TrainingRunType = Exclude<RunType, "DOWNLOAD" | "ODDS_DOWNLOAD" | "PREDICTIONS_SNAPSHOT">;

export type RunResult =
  | {
      ok: true;
      status: number;
      contentType: string | null;
      // Set by the simulation route from the X-Networks-Used header.
      networksUsed?: number;
      text: string;
    }
  | {
      ok: false;
      status: number | null;
      code: string | null;
      message: string;
      correlationId: string | null;
      details: string[];
    };

interface StartRunInput {
  baseUrl: string;
  port: number;
  sport: string;
  runType: TrainingRunType;
  body: Record<string, unknown>;
  leaseId?: string;
  fetchImpl?: (url: string, init?: RequestInit) => Promise<Response>;
}

const ROUTES: Record<TrainingRunType, { path: string; expectedStatus: number }> = {
  SINGLE_TRAINING: { path: "networks", expectedStatus: 200 },
  BATCH_TRAINING: { path: "networks/batch", expectedStatus: 202 },
  SIMULATION: { path: "simulations", expectedStatus: 200 },
};

export async function startRun({
  baseUrl,
  port,
  sport,
  runType,
  body,
  leaseId,
  fetchImpl = fetch,
}: StartRunInput): Promise<RunResult> {
  const route = ROUTES[runType];
  const url = `${baseUrl}:${port}/${sport}/${route.path}`;

  let response: Response;
  try {
    response = await fetchImpl(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(leaseId ? { "X-Worker-Lease": leaseId } : {}) },
      body: JSON.stringify(body),
    });
  } catch {
    return {
      ok: false,
      status: null,
      code: null,
      message: `Could not reach SportsNeurd on port ${port}.`,
      correlationId: null,
      details: [],
    };
  }

  if (response.status === route.expectedStatus) {
    const networksHeader = response.headers.get("X-Networks-Used");
    return {
      ok: true,
      status: response.status,
      contentType: response.headers.get("Content-Type"),
      networksUsed: networksHeader !== null && /^\d+$/.test(networksHeader) ? Number(networksHeader) : undefined,
      text: await response.text(),
    };
  }

  return readError(response);
}

async function readError(response: Response): Promise<RunResult> {
  const fallback = `Request failed with status ${response.status}.`;
  let parsed: unknown = null;
  try {
    parsed = JSON.parse(await response.text());
  } catch {
    parsed = null;
  }
  const obj = (parsed ?? {}) as Record<string, unknown>;
  return {
    ok: false,
    status: response.status,
    code: typeof obj.code === "string" ? obj.code : null,
    message: typeof obj.message === "string"
      ? obj.message
      : typeof obj.detail === "string" ? obj.detail : fallback,
    correlationId:
      typeof obj.correlationId === "string" ? obj.correlationId : null,
    details: Array.isArray(obj.details)
      ? obj.details.map((d) => String(d))
      : [],
  };
}

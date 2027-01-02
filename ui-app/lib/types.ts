export type RunState = "RUNNING" | "IDLE";

export type RunType =
  | "SINGLE_TRAINING"
  | "BATCH_TRAINING"
  | "SIMULATION"
  | "DOWNLOAD"
  | "ODDS_DOWNLOAD"
  | "PREDICTIONS_SNAPSHOT";

export type RunOutcome = "COMPLETED" | "FAILED" | "CANCELLED";

export interface RunProgress {
  current: number;
  total: number;
  percent: number;
}

export interface RunStatus {
  state: RunState;
  runType: RunType | null;
  sport: string | null;
  correlationId: string | null;
  startedAtMillis: number | null;
  endedAtMillis: number | null;
  activity: string | null;
  progress: RunProgress | null;
  outcome: RunOutcome | null;
  savedNetworks: number | null;
  requestBody: Record<string, unknown> | null;
  dataLocations?: string[];
  result: string | null;
  estimatedRemainingSeconds: number | null;
}

export interface StatusResponse {
  port: number;
  startedAtMillis: number;
  runs: RunStatus[];
  role?: "manager" | "worker";
  managerId?: string | null;
  pid?: number;
}

export type Responder =
  | { kind: "sportsneurd"; port: number; status: StatusResponse }
  | { kind: "unknown"; port: number };

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

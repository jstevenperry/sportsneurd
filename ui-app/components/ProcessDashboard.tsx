"use client";

import { useEffect, useRef, useState } from "react";
import { RefreshIntervalSelect } from "@/components/RefreshIntervalSelect";
import { workerDescription } from "@/lib/status-client";
import type { FetchLike, Responder } from "@/lib/types";

const POLL_INTERVAL_OPTIONS_MS = [2000, 5000, 10000, 20000, 30000];
const CPU_GAUGE_MAX = 300;

const SEGMENTS = [
  { name: "a", points: "8,2 34,2 30,7 12,7" },
  { name: "b", points: "35,5 39,9 39,33 35,37 33,33 33,9" },
  { name: "c", points: "35,39 39,43 39,65 35,69 33,65 33,43" },
  { name: "d", points: "8,69 12,65 30,65 34,69 30,73 12,73" },
  { name: "e", points: "5,39 9,43 9,65 5,69 2,65 2,43" },
  { name: "f", points: "5,5 9,9 9,33 5,37 2,33 2,9" },
  { name: "g", points: "8,37 12,33 30,33 34,37 30,41 12,41" },
];
const DIGIT_SEGMENTS: Record<string, string> = {
  "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg",
  "5": "acdfg", "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg",
};

type ProcessResponder = Extract<Responder, { kind: "sportsneurd" }>;

interface ProcessMetrics {
  cpuSeconds: number;
  sampledAt: number;
  cpuCount: number;
  memoryBytes: number;
  systemMemoryBytes: number;
  threads: number;
  uptimeSeconds: number;
  diskReadBytes?: number | null;
  diskWriteBytes?: number | null;
}

interface ProcessDashboardProps {
  manager: ProcessResponder;
  responders: Responder[];
  baseUrl: string;
  fetchImpl?: FetchLike;
}

function isMetrics(value: unknown): value is ProcessMetrics {
  if (typeof value !== "object" || value === null) return false;
  const fields = ["cpuSeconds", "sampledAt", "cpuCount", "memoryBytes", "systemMemoryBytes", "threads", "uptimeSeconds"] as const;
  return fields.every((field) => {
    const fieldValue: unknown = Reflect.get(value, field);
    return typeof fieldValue === "number" && Number.isFinite(fieldValue);
  }) &&
    "cpuCount" in value && typeof value.cpuCount === "number" && value.cpuCount > 0 &&
    "systemMemoryBytes" in value && typeof value.systemMemoryBytes === "number" && value.systemMemoryBytes > 0;
}

function formatUptime(seconds: number): string {
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  return [hours, minutes, rest].map((part) => String(part).padStart(2, "0")).join(":");
}

function diskRate(current: number | null | undefined, previous: number | null | undefined, elapsed: number): number | null {
  if (typeof current !== "number" || typeof previous !== "number" || elapsed <= 0 || current < previous) return null;
  return (current - previous) / elapsed / 1024 ** 2;
}

function Gauge({ label, value, max, warnAtMax = false }: { label: string; value: number | null; max: number | null; warnAtMax?: boolean }) {
  const display = value === null ? "—" : `${value.toFixed(1)}%`;
  const arc = value === null || max === null ? 0 : Math.max(0, Math.min(100, value / max * 100));
  const atLimit = warnAtMax && value !== null && max !== null && value >= max;
  return (
    <div className={`process-gauge${atLimit ? " process-gauge-limit" : ""}`}>
      <svg viewBox="0 0 120 90" role="img" aria-label={`${label}: ${display}`}>
        <path className="process-gauge-face" d="M 4 65 A 56 56 0 0 1 116 65 L 116 70 L 4 70 Z" />
        <path className="process-gauge-bezel" d="M 7 65 A 53 53 0 0 1 113 65" />
        <path className="process-gauge-track" d="M 10 65 A 50 50 0 0 1 110 65" pathLength="100" />
        <path className="process-gauge-value" d="M 10 65 A 50 50 0 0 1 110 65" pathLength="100" strokeDasharray={`${arc} 100`} />
        {Array.from({ length: 11 }, (_, index) => {
          const angle = -Math.PI + index * Math.PI / 10;
          const major = index % 2 === 0;
          const inner = major ? 38 : 41;
          return (
            <g key={index}>
              <line
                className="process-gauge-tick"
                x1={60 + inner * Math.cos(angle)} y1={65 + inner * Math.sin(angle)}
                x2={60 + 46 * Math.cos(angle)} y2={65 + 46 * Math.sin(angle)}
              />
              {major && max !== null && (
                <text className="process-gauge-mark" x={60 + 30 * Math.cos(angle)} y={65 + 30 * Math.sin(angle)} textAnchor="middle" dominantBaseline="middle">
                  {index * max / 10}
                </text>
              )}
            </g>
          );
        })}
        {value !== null && (
          <line className="process-gauge-needle" x1="60" y1="65" x2="60" y2="25" transform={`rotate(${arc * 1.8 - 90} 60 65)`} />
        )}
        <circle className="process-gauge-hub" cx="60" cy="65" r="3.5" />
        <text className="process-gauge-readout" x="60" y="86" textAnchor="middle">{`${label.toUpperCase()} ${display}`}</text>
      </svg>
    </div>
  );
}

function SevenSegmentDisplay({ value, label }: { value: string; label: string }) {
  let width = 0;
  const symbols: { character: string; x: number }[] = [];
  for (const character of value) {
    symbols.push({ character, x: width });
    width += character === "." || character === ":" ? 14 : 42;
  }
  return (
    <svg className="process-segment-digits" role="img" aria-label={label} viewBox={`0 0 ${width} 76`}>
      {symbols.map(({ character, x }, index) => (
        character === "." || character === ":" ? (
          <g key={index} data-separator={character} transform={`translate(${x} 0)`}>
            {character === ":" && <circle className="segment-on" cx="7" cy="25" r="4" />}
            <circle className="segment-on" cx="7" cy={character === ":" ? "51" : "68"} r="4" />
          </g>
        ) : (
          <g key={index} data-digit={character} transform={`translate(${x} 0)`}>
            {SEGMENTS.map((segment) => (
              <polygon
                key={segment.name}
                data-segment={segment.name}
                className={DIGIT_SEGMENTS[character].includes(segment.name) ? "segment-on" : "segment-off"}
                points={segment.points}
              />
            ))}
          </g>
        )
      ))}
    </svg>
  );
}

function DiskRate({ label, rate }: { label: string; rate: number | null }) {
  if (rate === null) return <span role="img" aria-label={`${label} rate unavailable`}>—</span>;
  const value = rate.toFixed(3);
  return <><SevenSegmentDisplay value={value} label={`${label} ${value} MiB/s`} /><span aria-hidden="true">MiB/s</span></>;
}

function ProcessCard({
  process, baseUrl, fetchImpl, intervalMs,
}: {
  process: ProcessResponder;
  baseUrl: string;
  fetchImpl: FetchLike;
  intervalMs: number;
}) {
  const [sample, setSample] = useState<{ metrics: ProcessMetrics; cpu: number | null; diskRead: number | null; diskWrite: number | null; receivedAt: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [clockNow, setClockNow] = useState(() => performance.now());
  const previous = useRef<ProcessMetrics | null>(null);

  useEffect(() => {
    const timer = setInterval(() => setClockNow(performance.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    async function poll() {
      try {
        const response = await fetchImpl(`${baseUrl}:${process.port}/status/metrics`, { signal: controller.signal });
        if (!response.ok) throw new Error(`Could not load process metrics (status ${response.status}).`);
        const data: unknown = await response.json();
        if (!isMetrics(data)) throw new Error("The process returned invalid metrics.");
        if (stopped) return;
        const prior = previous.current;
        const elapsed = prior ? data.sampledAt - prior.sampledAt : 0;
        const cpu = prior && elapsed > 0 && data.cpuSeconds >= prior.cpuSeconds
          ? (data.cpuSeconds - prior.cpuSeconds) / elapsed * 100
          : null;
        const diskRead = diskRate(data.diskReadBytes, prior?.diskReadBytes, elapsed);
        const diskWrite = diskRate(data.diskWriteBytes, prior?.diskWriteBytes, elapsed);
        previous.current = data;
        setSample({ metrics: data, cpu, diskRead, diskWrite, receivedAt: performance.now() });
        setError(null);
      } catch (caught) {
        if (stopped) return;
        setError(caught instanceof Error ? caught.message : String(caught));
      }
      if (!stopped) timer = setTimeout(poll, intervalMs);
    }
    void poll();
    return () => {
      stopped = true;
      controller.abort();
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [baseUrl, process.port, fetchImpl, intervalMs]);

  const label = `${process.status.role === "manager" ? "Manager" : "Worker"} · Port ${process.port}`;
  const metrics = sample?.metrics;
  const uptime = sample
    ? formatUptime(sample.metrics.uptimeSeconds + Math.max(0, (clockNow - sample.receivedAt) / 1000))
    : null;
  const memory = metrics ? (metrics.memoryBytes / 1024 ** 2).toFixed(1) : null;
  return (
    <section className="process-metric-card" aria-label={label}>
      <div className="process-metric-content">
        <h3>
          {label} · PID {process.status.pid ?? "unavailable"}
          {process.status.role === "worker" && (
            <>{" · "}<span className="process-metric-activity">{workerDescription(process.status)}</span></>
          )}
        </h3>
        {error && <p role="alert">{error}</p>}
        <div className="process-summary">
          <div className="process-gauges">
            <Gauge label="CPU" value={sample?.cpu ?? null} max={CPU_GAUGE_MAX} warnAtMax />
            <Gauge label="Memory" value={metrics ? metrics.memoryBytes / metrics.systemMemoryBytes * 100 : null} max={100} />
          </div>
          <dl className="process-metric-details">
            <div>
              <dt><span className="pill-label">Threads</span></dt>
              <dd className="process-metric-readout">
                {metrics ? <SevenSegmentDisplay value={String(metrics.threads)} label={`${metrics.threads} threads`} /> : <span role="img" aria-label="Thread count unavailable">—</span>}
              </dd>
            </div>
            <div>
              <dt><span className="pill-label">Memory</span></dt>
              <dd className="process-metric-readout">
                {memory === null ? "—" : <><SevenSegmentDisplay value={memory} label={`${memory} MiB`} /><span aria-hidden="true">MiB</span></>}
              </dd>
            </div>
            <div>
              <dt><span className="pill-label">Uptime</span></dt>
              <dd className="process-metric-readout">
                {uptime === null ? "—" : <SevenSegmentDisplay value={uptime} label={uptime} />}
              </dd>
            </div>
            <div>
              <dt><span className="pill-label">Disk read</span></dt>
              <dd className="process-metric-readout"><DiskRate label="Disk read" rate={sample?.diskRead ?? null} /></dd>
            </div>
            <div>
              <dt><span className="pill-label">Disk write</span></dt>
              <dd className="process-metric-readout"><DiskRate label="Disk write" rate={sample?.diskWrite ?? null} /></dd>
            </div>
          </dl>
        </div>
      </div>
    </section>
  );
}

export function ProcessDashboard({
  manager, responders, baseUrl, fetchImpl = fetch,
}: ProcessDashboardProps) {
  const [refreshIntervalMs, setRefreshIntervalMs] = useState(2000);
  const workers = responders.filter(
    (item): item is ProcessResponder => item.kind === "sportsneurd" &&
      item.status.role === "worker" && !!manager.status.managerId &&
      item.status.managerId === manager.status.managerId,
  );
  return (
    <section aria-label="Process statistics">
      <div className="process-dashboard-heading">
        <h2>Process statistics</h2>
        <RefreshIntervalSelect
          value={refreshIntervalMs}
          onChange={setRefreshIntervalMs}
          options={POLL_INTERVAL_OPTIONS_MS}
        />
      </div>
      <div className="process-dashboard">
        {[manager, ...workers].map((process) => (
          <ProcessCard key={`${process.port}/${process.status.startedAtMillis}`} process={process} baseUrl={baseUrl} fetchImpl={fetchImpl} intervalMs={refreshIntervalMs} />
        ))}
      </div>
    </section>
  );
}

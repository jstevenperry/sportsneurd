"use client";

import { useEffect, useState } from "react";
import Image from "next/image";
import { AdminView } from "@/components/AdminView";
import { AnalyticsView, type AnalyticsCache } from "@/components/AnalyticsView";
import { AutomaticJobsView } from "@/components/AutomaticJobsView";
import { PredictionsView } from "@/components/PredictionsView";
import { ProcessDashboard } from "@/components/ProcessDashboard";
import { ProcessList } from "@/components/ProcessList";
import { ProcessLogs } from "@/components/ProcessLogs";
import { RunForm } from "@/components/RunForm";
import { RunTable } from "@/components/RunTable";
import { config } from "@/lib/config";
import { pickSportsneurdPort } from "@/lib/analytics-client";
import { scanPorts, startPolling } from "@/lib/scanner";
import { requestShutdown } from "@/lib/shutdown-client";
import { formatStartedAt } from "@/lib/status-client";
import type { Responder } from "@/lib/types";
import { acquireWorker } from "@/lib/worker-client";

type AdminScreen = "settings" | "jobs";

export default function Home() {
  const [responders, setResponders] = useState<Responder[]>([]);
  const [reservedPorts] = useState(() => new Set<number>());
  const [selectedPort, setSelectedPort] = useState<number | null>(null);
  const [shutdownMessage, setShutdownMessage] = useState<string | null>(null);
  const [selectedSport, setSelectedSport] = useState<string | null>(null);
  const [refreshIntervalMs, setRefreshIntervalMs] = useState(90000);
  const [selectedAnalyticsSport, setSelectedAnalyticsSport] = useState<string | null>(null);
  const [analyticsCache] = useState<AnalyticsCache>(() => new Map());
  const [selectedStartRun, setSelectedStartRun] = useState(false);
  const [selectedAdminScreen, setSelectedAdminScreen] = useState<AdminScreen | null>(null);

  useEffect(
    () =>
      startPolling({
        scan: () =>
          scanPorts({
            baseUrl: config.baseUrl,
            portStart: config.portStart,
            portEnd: config.portEnd,
            timeoutMs: config.portTimeoutMs,
          }),
        intervalMs: config.pollIntervalMs,
        onResults: setResponders,
      }),
    [],
  );

  const selected = responders.find((r) => r.port === selectedPort) ?? null;
  const busy =
    selected?.kind === "sportsneurd" &&
    selected.status.runs.some((run) => run.state === "RUNNING");

  async function handleShutdown(port: number) {
    const result = await requestShutdown(config.baseUrl, port);
    setShutdownMessage(result.ok ? "Shutting down..." : result.message);
  }

  return (
    <main>
      <div className="brand-header">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src="/SportsNeurdBanner.png"
          alt="SportsNeurd banner"
          className="brand-banner"
        />
        <h1>SportsNeurd Control</h1>
        <Image
          src="/brain-sports-analytics-icon.png"
          alt="Brain Sports Analytics icon"
          width={256}
          height={256}
          className="brand-icon"
          priority
        />
      </div>
      <div className="panels">
        <aside>
          <h2>Admin</h2>
          <ul>
            <li>
              <button
                type="button"
                aria-pressed={selectedAdminScreen === "settings"}
                onClick={() => {
                  setSelectedAdminScreen("settings");
                  setSelectedSport(null);
                  setSelectedAnalyticsSport(null);
                  setSelectedPort(null);
                  setSelectedStartRun(false);
                  setShutdownMessage(null);
                }}
              >
                SETTINGS
              </button>
            </li>
            <li>
              <button
                type="button"
                aria-pressed={selectedAdminScreen === "jobs"}
                onClick={() => {
                  setSelectedAdminScreen("jobs");
                  setSelectedSport(null);
                  setSelectedAnalyticsSport(null);
                  setSelectedPort(null);
                  setSelectedStartRun(false);
                  setShutdownMessage(null);
                }}
              >
                AUTOMATIC JOBS
              </button>
            </li>
          </ul>

          <h2>Predictions</h2>
          <ul>
            {config.sports.map((sport) => (
              <li key={sport}>
                <button
                  type="button"
                  aria-pressed={selectedSport === sport}
                  onClick={() => {
                    setSelectedSport(sport);
                    setSelectedAdminScreen(null);
                    setSelectedAnalyticsSport(null);
                    setSelectedPort(null);
                    setSelectedStartRun(false);
                    setShutdownMessage(null);
                  }}
                >
                  {sport.toUpperCase()}
                </button>
              </li>
            ))}
          </ul>

          <h2>Analytics</h2>
          <ul>
            {config.sports.map((sport) => (
              <li key={sport}>
                <button
                  type="button"
                  aria-pressed={selectedAnalyticsSport === sport}
                  onClick={() => {
                    setSelectedAnalyticsSport(sport);
                    setSelectedAdminScreen(null);
                    setSelectedSport(null);
                    setSelectedPort(null);
                    setSelectedStartRun(false);
                    setShutdownMessage(null);
                  }}
                >
                  {sport.toUpperCase()}
                </button>
              </li>
            ))}
          </ul>

          <h2>Processes</h2>
          <ProcessList
            responders={responders}
            selectedPort={selectedPort}
            onSelect={(port) => {
              setSelectedPort(port);
              setSelectedAdminScreen(null);
              setSelectedSport(null);
              setSelectedAnalyticsSport(null);
              setSelectedStartRun(false);
              setShutdownMessage(null);
            }}
          />

        </aside>

        <div className="detail">
          {selectedStartRun && (
            <RunForm
              baseUrl={config.baseUrl}
              metadataPort={pickSportsneurdPort(responders)}
              sports={config.sports}
              acquireTarget={() => acquireWorker(config.baseUrl, responders, reservedPorts)}
            />
          )}

          {selectedAdminScreen === "settings" && (
            <AdminView baseUrl={config.baseUrl} port={pickSportsneurdPort(responders)} />
          )}

          {selectedAdminScreen === "jobs" && (
            <AutomaticJobsView baseUrl={config.baseUrl} port={pickSportsneurdPort(responders)} />
          )}

          {selectedSport && (
            <PredictionsView key={selectedSport} sport={selectedSport} />
          )}

          {selectedAnalyticsSport && (
            <AnalyticsView
              key={selectedAnalyticsSport}
              sport={selectedAnalyticsSport}
              responders={responders}
              refreshIntervalMs={refreshIntervalMs}
              onRefreshIntervalChange={setRefreshIntervalMs}
              summaryCache={analyticsCache}
            />
          )}

          {!selectedStartRun && !selectedAdminScreen && !selectedSport && !selectedAnalyticsSport && !selected && (
            <p>Select a process to see its status.</p>
          )}

          {selected?.kind === "unknown" && (
            <p>Port {selected.port} is not SportsNeurd.</p>
          )}

          {selected?.kind === "sportsneurd" && (
            <section>
              <div className="status-heading">
                <h2>Status on port {selected.port}</h2>
                {selected.status.role && (
                  <span>
                    <span className="pill-label">PID</span>{" "}
                    <strong>{selected.status.pid ?? "unavailable"}</strong>
                  </span>
                )}
                <span>
                  <span className="pill-label">When started</span>{" "}
                  <strong>{formatStartedAt(selected.status.startedAtMillis)}</strong>
                </span>
                <button
                  type="button"
                  className="lcars-button"
                  disabled={busy}
                  onClick={() => handleShutdown(selected.port)}
                >
                  Shut down process
                </button>
                {selected.status.role === "manager" && (
                  <button
                    type="button"
                    className="lcars-button"
                    onClick={() => {
                      setSelectedStartRun(true);
                      setSelectedAdminScreen(null);
                      setSelectedPort(null);
                      setSelectedSport(null);
                      setSelectedAnalyticsSport(null);
                      setShutdownMessage(null);
                    }}
                  >
                    START RUN
                  </button>
                )}
              </div>
              {shutdownMessage && <p>{shutdownMessage}</p>}
              {selected.status.role === "manager" && (
                <ProcessDashboard manager={selected} responders={responders} baseUrl={config.baseUrl} />
              )}
              <RunTable
                runs={selected.status.runs}
                baseUrl={config.baseUrl}
                port={selected.port}
              />
              {selected.status.role === "worker" && (
                <ProcessLogs
                  key={`${selected.port}/${selected.status.startedAtMillis}`}
                  baseUrl={config.baseUrl}
                  port={selected.port}
                />
              )}
            </section>
          )}
        </div>
      </div>
    </main>
  );
}


"use client";

import { useState, useSyncExternalStore } from "react";
import { PredictionTables } from "@/components/PredictionTables";
import { PredictionProgress } from "@/components/PredictionProgress";
import { config } from "@/lib/config";
import { scoreByTeam, buildResultsHtml, predictionsFileName } from "@/lib/predictions";
import { getRunState, runPrediction, subscribeToRuns } from "@/lib/prediction-runs";

interface PredictionsViewProps {
  sport: string;
}

export function PredictionsView({ sport }: PredictionsViewProps) {
  const run = useSyncExternalStore(subscribeToRuns, () => getRunState(sport));
  const [lookbackInput, setLookbackInput] = useState(run.lookbackInput);
  const [hideRecentNoOdds, setHideRecentNoOdds] = useState(false);
  const [hideNoOdds, setHideNoOdds] = useState(false);

  const { phase, error, port, schedule, ranking, networksUsed, elapsedMillis } = run;
  const lookbackValid = /^\d+$/.test(lookbackInput.trim());
  const busy = phase === "loading" || phase === "simulating";

  function startPredictions() {
    void runPrediction(sport, {
      lookbackInput: lookbackInput.trim(),
      scan: {
        baseUrl: config.baseUrl,
        portStart: config.portStart,
        portEnd: config.portEnd,
        timeoutMs: config.portTimeoutMs,
      },
    });
  }

  function downloadResults() {
    if (!schedule || !ranking) return;
    const html = buildResultsHtml({
      sport,
      schedule,
      scores: scoreByTeam(ranking.rows),
      hideRecentNoOdds,
      hideUpcomingNoOdds: hideNoOdds,
    });
    const url = URL.createObjectURL(new Blob([html], { type: "text/html" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = predictionsFileName(sport, schedule.tournamentYear, new Date());
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="predictions">
      <h2>Predictions: {sport.toUpperCase()}</h2>
      <div className="predictions-controls">
        <label>
          <span className="pill-label">Lookback days</span>{" "}
          <input
            type="number"
            min={0}
            step={1}
            value={lookbackInput}
            onChange={(event) => setLookbackInput(event.target.value)}
            disabled={busy}
          />
        </label>
        <button type="button" onClick={startPredictions} disabled={!lookbackValid || busy}>
          Run predictions
        </button>
        {phase === "ready" && ranking && (
          <button type="button" onClick={downloadResults}>
            Download Results
          </button>
        )}
      </div>
      {!lookbackValid && <p>Lookback must be a whole number of days, 0 or more.</p>}
      {error && <p role="alert">{error}</p>}

      {phase === "simulating" && schedule && run.startedAt !== null && port !== null && (
          <PredictionProgress
            port={port}
            sport={sport}
            tournamentYear={schedule.tournamentYear}
            startedAt={run.startedAt}
          />
      )}

      {phase === "ready" && schedule && ranking && (
        <PredictionTables
          schedule={schedule}
          scores={scoreByTeam(ranking.rows)}
          sport={sport}
          networksUsed={networksUsed}
          elapsedMillis={elapsedMillis}
          hideRecentNoOdds={hideRecentNoOdds}
          onToggleRecentNoOdds={() => setHideRecentNoOdds((hidden) => !hidden)}
          hideNoOdds={hideNoOdds}
          onToggleNoOdds={() => setHideNoOdds((hidden) => !hidden)}
        />
      )}
    </section>
  );
}

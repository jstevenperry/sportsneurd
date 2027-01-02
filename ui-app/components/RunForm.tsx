"use client";

import { useEffect, useState, type FormEvent } from "react";
import { fetchNetworksMetadata, type FieldMeta } from "@/lib/metadata-client";
import { fetchTrainingYears } from "@/lib/training-years-client";
import { fetchTournamentYears } from "@/lib/tournament-years-client";
import { defaultText, moveYear, optionsFor, textFromYears, yearsFromText } from "@/lib/form-values";
import { fieldsForRunType, markRequiredFields } from "@/lib/run-types";
import { buildRequestBody } from "@/lib/request-builder";
import { startRun, type RunResult } from "@/lib/run-client";
import {
  ALL_SEASONS,
  downloadYearOptions,
  startDownload,
  startOddsDownload,
} from "@/lib/download-client";
import { startPredictionsSnapshot } from "@/lib/snapshot-client";
import type { FetchLike, RunType } from "@/lib/types";
import type { WorkerLease } from "@/lib/worker-client";

const RUN_TYPES: { value: RunType; label: string }[] = [
  { value: "SINGLE_TRAINING", label: "Single training" },
  { value: "BATCH_TRAINING", label: "Batch training" },
  { value: "SIMULATION", label: "Simulation" },
  { value: "DOWNLOAD", label: "Download Season Data" },
  { value: "ODDS_DOWNLOAD", label: "Download Odds" },
  { value: "PREDICTIONS_SNAPSHOT", label: "Predictions snapshot" },
];

const YEAR_FIELDS = new Set(["years_to_train", "years_to_evaluate"]);
const OTHER_YEAR_FIELD: Record<string, string> = {
  years_to_train: "years_to_evaluate",
  years_to_evaluate: "years_to_train",
};

interface RunFormProps {
  baseUrl: string;
  metadataPort: number | null;
  sports: string[];
  acquireTarget: () => Promise<WorkerLease | null>;
  fetchImpl?: FetchLike;
}

const NO_IDLE_MESSAGE = "No idle SportsNeurd process is available. Start one, or wait for a run to finish.";

type Loaded =
  | { key: string; fields: FieldMeta[]; years: number[]; tournamentYears: number[] }
  | { key: string; error: string };

export function RunForm({ baseUrl, metadataPort, sports, acquireTarget, fetchImpl }: RunFormProps) {
  const [sport, setSport] = useState(sports[0] ?? "");
  const [runType, setRunType] = useState<RunType>("SINGLE_TRAINING");
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<string[]>([]);
  const [showOptional, setShowOptional] = useState(false);
  const [result, setResult] = useState<RunResult | null>(null);
  const [pending, setPending] = useState(false);
  const [downloadYears, setDownloadYears] = useState<string[]>([]);
  const [downloadMessage, setDownloadMessage] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [releaseError, setReleaseError] = useState<string | null>(null);
  const isDownload = runType === "DOWNLOAD";
  const isOddsDownload = runType === "ODDS_DOWNLOAD";
  const isSnapshot = runType === "PREDICTIONS_SNAPSHOT";
  const usesTrainingFields = !isDownload && !isOddsDownload && !isSnapshot;

  const key = `${metadataPort}/${sport}`;

  useEffect(() => {
    if (metadataPort === null) return;
    let active = true;
    Promise.all([
      fetchNetworksMetadata(baseUrl, metadataPort, sport, fetchImpl),
      fetchTrainingYears(baseUrl, metadataPort, sport, fetchImpl),
      fetchTournamentYears(baseUrl, metadataPort, sport, fetchImpl),
    ])
      .then(([fields, years, tournamentYears]) => {
        if (active) setLoaded({ key, fields: markRequiredFields(fields), years, tournamentYears });
      })
      .catch((error: unknown) => {
        if (active) {
          setLoaded({
            key,
            error: error instanceof Error ? error.message : String(error),
          });
        }
      });
    return () => {
      active = false;
    };
  }, [baseUrl, metadataPort, sport, key, fetchImpl]);

  const current = loaded?.key === key ? loaded : null;
  const allFields = current && "fields" in current ? current.fields : [];
  const years = current && "years" in current ? current.years : [];
  const tournamentYears = current && "tournamentYears" in current ? current.tournamentYears : [];
  const visible = fieldsForRunType(allFields, runType);
  const displayed = showOptional ? visible : visible.filter((f) => f.required);

  function choicesFor(field: FieldMeta): string[] | null {
    if (field.name === "tournament_year") {
      return [...tournamentYears].sort((a, b) => b - a).map(String);
    }
    return optionsFor(field);
  }

  function valueOf(field: FieldMeta): string {
    return field.name in edits ? edits[field.name] : defaultText(field.default);
  }

  function setValue(name: string, value: string) {
    setEdits((prev) => ({ ...prev, [name]: value }));
  }

  function toggleYear(name: string, year: number, checked: boolean) {
    const other = OTHER_YEAR_FIELD[name];
    const values = {
      selected: valueOf(visibleField(name)),
      other: valueOf(visibleField(other)),
    };
    const moved = moveYear(values.selected, values.other, year, checked);
    setEdits((prev) => ({ ...prev, [name]: moved.selected, [other]: moved.other }));
  }

  function toggleAllYears(name: string) {
    const other = OTHER_YEAR_FIELD[name];
    const selected = yearsFromText(valueOf(visibleField(name)));
    const allSelected = years.length > 0 && years.every((y) => selected.includes(y));
    setEdits((prev) => ({
      ...prev,
      [name]: allSelected ? "" : textFromYears(years),
      ...(allSelected ? {} : { [other]: "" }),
    }));
  }

  function visibleField(name: string): FieldMeta {
    const field = allFields.find((f) => f.name === name);
    return field ?? { name, alias: name, type: "string", required: false, default: null, choices: null };
  }

  async function withTarget<T>(action: (lease: WorkerLease) => Promise<T>): Promise<T> {
    const lease = await acquireTarget();
    if (!lease) throw new Error(NO_IDLE_MESSAGE);
    try {
      await lease.renew();
      return await action(lease);
    } finally {
      try {
        await lease.release();
      } catch (error) {
        setReleaseError(`Could not release worker: ${error instanceof Error ? error.message : String(error)}`);
      }
    }
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setReleaseError(null);
    if (isDownload) {
      await submitDownload();
      return;
    }
    if (isOddsDownload) {
      await submitOddsDownload();
      return;
    }
    if (isSnapshot) {
      await submitSnapshot();
      return;
    }
    const values: Record<string, string> = {};
    for (const field of visible) values[field.name] = valueOf(field);
    const built = buildRequestBody(visible, values);
    if (!built.ok) {
      setErrors(built.errors);
      setResult(null);
      return;
    }
    setErrors([]);
    setPending(true);
    try {
      const outcome = await withTarget((lease) => startRun({
        baseUrl,
        port: lease.port,
        sport,
        runType: runType as Exclude<RunType, "DOWNLOAD" | "ODDS_DOWNLOAD" | "PREDICTIONS_SNAPSHOT">,
        body: built.body,
        leaseId: lease.leaseId,
        fetchImpl,
      }));
      setResult(outcome);
    } catch (error) {
      setErrors([error instanceof Error ? error.message : String(error)]);
      setResult(null);
    } finally {
      setPending(false);
    }
  }

  async function submitDownload() {
    if (downloadYears.length === 0) {
      setDownloadError("Select at least one year or ALL.");
      setDownloadMessage(null);
      return;
    }
    setDownloadError(null);
    setDownloadMessage(null);
    setPending(true);
    try {
      const outcome = await withTarget((lease) =>
        startDownload(baseUrl, lease.port, sport, downloadYears, fetchImpl, lease.leaseId),
      );
      if (outcome.ok) {
        setDownloadMessage(`Download started (job ${outcome.jobId}).`);
      } else {
        setDownloadError(outcome.message);
      }
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : String(error));
    } finally {
      setPending(false);
    }
  }

  async function submitOddsDownload() {
    setDownloadError(null);
    setDownloadMessage(null);
    setPending(true);
    try {
      const outcome = await withTarget((lease) =>
        startOddsDownload(baseUrl, lease.port, sport, fetchImpl, lease.leaseId),
      );
      if (outcome.ok) {
        setDownloadMessage(outcome.message);
      } else {
        setDownloadError(outcome.message);
      }
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : String(error));
    } finally {
      setPending(false);
    }
  }

  async function submitSnapshot() {
    setDownloadError(null);
    setDownloadMessage(null);
    setPending(true);
    try {
      const outcome = await withTarget((lease) =>
        startPredictionsSnapshot(baseUrl, lease.port, sport, fetchImpl, lease.leaseId),
      );
      if (outcome.ok) {
        setDownloadMessage(outcome.message);
      } else {
        setDownloadError(outcome.message);
      }
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : String(error));
    } finally {
      setPending(false);
    }
  }

  function toggleDownloadYear(value: string, checked: boolean) {
    setDownloadYears((prev) => {
      const without = prev.filter((y) => y !== value);
      if (!checked) return without;
      return value === ALL_SEASONS ? [ALL_SEASONS] : [...without.filter((y) => y !== ALL_SEASONS), value];
    });
  }

  const currentYear = new Date().getFullYear();
  const fieldsReady = usesTrainingFields && !!current && "fields" in current;
  const submitButton = (
    <button
      type="submit"
      className="lcars-button"
      disabled={pending || (usesTrainingFields && !fieldsReady)}
    >
      Start run
    </button>
  );

  return (
    <section className="run-form">
      <h2>Start a run</h2>
      <form onSubmit={onSubmit}>
        <div className="controls">
        <label>
          <span className="pill-label">Sport</span>{" "}
          <select
            value={sport}
            onChange={(e) => {
              setSport(e.target.value);
            }}
          >

            {sports.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="pill-label">Run type</span>{" "}
          <select
            value={runType}
            onChange={(e) => setRunType(e.target.value as RunType)}
          >
            {RUN_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
        </div>

        {usesTrainingFields && current && "error" in current && <p role="alert">{current.error}</p>}
        {usesTrainingFields && !current && <p>Loading fields…</p>}

        {isDownload && (
          <fieldset>
            <legend>Seasons (required)</legend>
            <div className="year-options">
              <label>
                <input
                  type="checkbox"
                  value={ALL_SEASONS}
                  checked={downloadYears.includes(ALL_SEASONS)}
                  onChange={(e) => toggleDownloadYear(ALL_SEASONS, e.target.checked)}
                />
                ALL
              </label>
              {downloadYearOptions(currentYear).map((year) => (
                <label key={year}>
                  <input
                    type="checkbox"
                    value={year}
                    checked={downloadYears.includes(String(year))}
                    onChange={(e) => toggleDownloadYear(String(year), e.target.checked)}
                  />
                  {year}
                </label>
              ))}
            </div>
          </fieldset>
        )}

        {usesTrainingFields && current && "fields" in current && (
          <fieldset>
            {displayed.map((field) => {
              if (YEAR_FIELDS.has(field.name)) {
                const selected = yearsFromText(valueOf(field));
                return (
                  <fieldset key={field.name} aria-labelledby={`year-label-${field.name}`}>
                    <div className="year-header">
                      <span id={`year-label-${field.name}`} className="year-label">
                        {field.alias}
                        {field.required && <span> (required)</span>}
                      </span>
                      <button
                        type="button"
                        className="legend-toggle"
                        data-active={selected.length === years.length && years.length > 0}
                        onClick={() => toggleAllYears(field.name)}
                      >
                        {selected.length === years.length && years.length > 0
                          ? "UNSELECT ALL"
                          : "SELECT ALL"}
                      </button>
                    </div>
                    <div className="year-options">
                    {years.map((year) => (
                      <label key={year}>
                        <input
                          type="checkbox"
                          value={year}
                          checked={selected.includes(year)}
                          onChange={(e) =>
                            toggleYear(field.name, year, e.target.checked)
                          }
                        />
                        {year}
                      </label>
                    ))}
                    </div>
                    {field.name === "years_to_evaluate" && (
                      <div className="toggle-row">
                        <button
                          type="button"
                          className="optional-toggle"
                          aria-pressed={showOptional}
                          data-active={showOptional}
                          onClick={() => setShowOptional((v) => !v)}
                        >
                          {showOptional ? "DISPLAY ONLY REQUIRED FIELDS" : "DISPLAY OPTIONAL FIELDS"}
                        </button>
                        {submitButton}
                      </div>
                    )}
                  </fieldset>
                );
              }

              const inputId = `field-${key}-${field.name}`;
              return (
                <div key={field.name} className="field-row">
                  <label htmlFor={inputId}>
                    {field.alias}
                    {field.required && <span> (required)</span>}
                  </label>
                  {choicesFor(field) ? (
                    <select
                      id={inputId}
                      value={valueOf(field)}
                      onChange={(e) => setValue(field.name, e.target.value)}
                    >
                      {!field.required && <option value="">(not set)</option>}
                      {field.required && <option value="">(choose one)</option>}
                      {choicesFor(field)?.map((choice) => (
                        <option key={choice} value={choice}>
                          {choice}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id={inputId}
                      type="text"
                      value={valueOf(field)}
                      onChange={(e) => setValue(field.name, e.target.value)}
                    />
                  )}
                </div>
              );
            })}
          </fieldset>
        )}

        {(!fieldsReady || !displayed.some((field) => field.name === "years_to_evaluate")) && submitButton}
      </form>

      {(isDownload || isOddsDownload || isSnapshot) && downloadError && <p role="alert">{downloadError}</p>}
      {(isDownload || isOddsDownload || isSnapshot) && downloadMessage && <p>{downloadMessage}</p>}
      {releaseError && <p role="alert">{releaseError}</p>}

      {errors.length > 0 && (
        <ul role="alert">
          {errors.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      )}

      {result?.ok && (
        <div>
          <p>Run started (HTTP {result.status}).</p>
        </div>
      )}

      {result && !result.ok && (
        <div role="alert">
          <p>
            {result.message}
            {result.code ? ` (${result.code})` : ""}
          </p>
          {result.correlationId && <p>Correlation ID: {result.correlationId}</p>}
          {result.details.length > 0 && (
            <ul>
              {result.details.map((detail) => (
                <li key={detail}>{detail}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

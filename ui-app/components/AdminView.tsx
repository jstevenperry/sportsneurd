"use client";

import { useEffect, useState } from "react";
import {
  fetchSettings,
  saveSetting,
  type AdminSettingRow,
} from "@/lib/settings-client";
import type { FetchLike } from "@/lib/types";
import { SETTING_DESCRIPTIONS } from "@/lib/settings-descriptions";

interface AdminViewProps {
  baseUrl: string;
  port: number | null;
  fetchImpl?: FetchLike;
}

export function AdminView({ baseUrl, port, fetchImpl }: AdminViewProps) {
  const [rows, setRows] = useState<AdminSettingRow[] | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (port === null) return;
    let active = true;
    fetchSettings({ baseUrl, port, fetchImpl })
      .then((list) => {
        if (!active) return;
        setRows(list);
        setDrafts(Object.fromEntries(list.map((row) => [row.key, row.value])));
      })
      .catch((caught: unknown) => {
        if (active) setError(messageOf(caught));
      });
    return () => {
      active = false;
    };
  }, [baseUrl, port, fetchImpl]);

  if (port === null) {
    return <p>No SportsNeurd manager is running.</p>;
  }

  const changedKeys = (rows ?? [])
    .filter((row) => (drafts[row.key] ?? "") !== row.value)
    .map((row) => row.key);

  async function saveChanges() {
    setError(null);
    for (const key of changedKeys) {
      try {
        const updated = await saveSetting({
          baseUrl,
          port: port as number,
          key,
          value: drafts[key] ?? "",
          fetchImpl,
        });
        setRows((current) =>
          current?.map((row) => (row.key === key ? updated : row)) ?? null,
        );
        setDrafts((current) => ({ ...current, [key]: updated.value }));
      } catch (caught) {
        setError(messageOf(caught));
        return;
      }
    }
  }

  return (
    <section className="admin-view">
      <h2>Admin settings</h2>
      <button
        type="button"
        className="lcars-button"
        disabled={changedKeys.length === 0}
        onClick={saveChanges}
      >
        Save changes
      </button>
      {error && <p role="alert">{error}</p>}
      {rows === null && !error && <p>Loading settings...</p>}
      {rows && (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th style={{ textAlign: "left", width: "40%" }}>Setting</th>
              <th style={{ textAlign: "left" }}>Value</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key}>
                <td style={{ padding: "4px 8px 4px 0" }}>
                  <label
                    className="pill-label"
                    htmlFor={`setting-${row.key}`}
                    title={SETTING_DESCRIPTIONS[row.key]}
                  >
                    {row.key}
                  </label>

                </td>
                <td style={{ padding: "4px 0 4px 8px" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <input
                      id={`setting-${row.key}`}
                      aria-label={row.key}
                      type="text"
                      style={{ flex: 1, minWidth: 0, boxSizing: "border-box" }}
                      value={drafts[row.key] ?? ""}
                      onChange={(event) =>
                        setDrafts((current) => ({ ...current, [row.key]: event.target.value }))
                      }
                    />
                    {row.restartRequired && (
                      <span
                        className="pill-label admin-restart-pill"
                        title="Saved, but the running manager keeps using its current value until it is restarted."
                      >
                        Restart required
                      </span>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function messageOf(caught: unknown): string {
  return caught instanceof Error ? caught.message : String(caught);
}

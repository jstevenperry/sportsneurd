"use client";

import { useId } from "react";

export const REFRESH_INTERVAL_OPTIONS_MS = [10000, 30000, 60000, 90000, 120000];

export function RefreshIntervalSelect({
  value,
  onChange,
  options = REFRESH_INTERVAL_OPTIONS_MS,
}: {
  value: number;
  onChange: (intervalMs: number) => void;
  options?: readonly number[];
}) {
  const id = useId();
  return (
    <div className="refresh-control">
      <label htmlFor={id}>
        <span className="pill-label">Refresh interval</span>
      </label>
      <select id={id} value={value} onChange={(event) => onChange(Number(event.target.value))}>
        {options.map((intervalMs) => (
          <option key={intervalMs} value={intervalMs}>
            {intervalMs / 1000} seconds
          </option>
        ))}
      </select>
    </div>
  );
}

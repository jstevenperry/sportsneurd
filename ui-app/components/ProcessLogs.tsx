"use client";

import { useEffect, useRef, useState } from "react";
import type { FetchLike } from "@/lib/types";

interface ProcessLogsProps {
  baseUrl: string;
  port: number;
  fetchImpl?: FetchLike;
  intervalMs?: number;
}

export function ProcessLogs({ baseUrl, port, fetchImpl = fetch, intervalMs = 2000 }: ProcessLogsProps) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [lineCount, setLineCount] = useState(20);
  const tailRef = useRef<HTMLTextAreaElement>(null);

  const end = text.endsWith("\n") ? text.length - 1 : text.length;
  let start = end;
  for (let count = 0; count < lineCount; count++) {
    if (start === 0) {
      start = -1;
      break;
    }
    start = text.lastIndexOf("\n", start - 1);
    if (start < 0) break;
  }
  const tail = text.slice(start + 1, end);

  useEffect(() => {
    tailRef.current?.style.removeProperty("height");
  }, [lineCount]);

  useEffect(() => {
    if (tailRef.current) tailRef.current.scrollTop = tailRef.current.scrollHeight;
  }, [tail]);

  useEffect(() => {
    let offset = 0;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    async function poll() {
      try {
        const response = await fetchImpl(`${baseUrl}:${port}/status/logs?offset=${offset}`, {
          signal: controller.signal,
        });
        if (!response.ok) throw new Error(`Could not load process logs (status ${response.status}).`);
        const body: unknown = await response.json();
        if (
          typeof body !== "object" || body === null ||
          !("text" in body) || typeof body.text !== "string" ||
          !("offset" in body) || typeof body.offset !== "number"
        ) {
          throw new Error("The process returned an invalid log response.");
        }
        if (stopped) return;
        offset = body.offset;
        setText((previous) => previous + body.text);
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
  }, [baseUrl, port, fetchImpl, intervalMs]);

  return (
    <section>
      <h3>Process logs</h3>
      {error && <p role="alert">{error}</p>}
      <label>
        Lines{" "}
        <select value={lineCount} onChange={(event) => setLineCount(Number(event.target.value))}>
          {[10, 20, 50, 100].map((count) => <option key={count} value={count}>{count}</option>)}
        </select>
      </label>
      <label className="process-log-tail">
        Log tail
        <textarea ref={tailRef} value={tail} readOnly rows={Math.min(lineCount, 50)} placeholder="No output yet." />
      </label>
      <details>
        <summary>Full log</summary>
        <pre className="process-logs">{text || "No output yet."}</pre>
      </details>
    </section>
  );
}

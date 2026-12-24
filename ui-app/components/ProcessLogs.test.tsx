import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProcessLogs } from "@/components/ProcessLogs";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("ProcessLogs", () => {
  it("shows a configurable live tail above the collapsed full log", async () => {
    const first = Array.from({ length: 25 }, (_, index) => `line ${index + 1}`).join("\n") + "\n";
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ text: first, offset: first.length }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ text: "line 26", offset: first.length + 7 }), { status: 200 }));
    const { container } = render(<ProcessLogs baseUrl="http://localhost" port={8288} fetchImpl={fetchImpl} intervalMs={30} />);

    const tail = screen.getByRole("textbox", { name: /log tail/i }) as HTMLTextAreaElement;
    expect(tail.readOnly).toBe(true);
    const count = screen.getByRole("combobox", { name: /lines/i }) as HTMLSelectElement;
    expect(count.value).toBe("20");
    expect(tail.rows).toBe(20);
    await waitFor(() => expect(tail.value).toContain("line 25"));
    expect(tail.value.split("\n")).toHaveLength(20);
    expect(tail.value.split("\n")[0]).toBe("line 6");

    const details = container.querySelector("details");
    expect(details?.open).toBe(false);
    expect(tail.compareDocumentPosition(details as Node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    tail.style.height = "400px";
    fireEvent.change(count, { target: { value: "10" } });
    expect(tail.rows).toBe(10);
    expect(tail.style.height).toBe("");
    await waitFor(() => expect(tail.value).toContain("line 26"));
    expect(tail.value.split("\n")).toHaveLength(10);
    expect(tail.value.split("\n")[0]).toBe("line 17");
    fireEvent.change(count, { target: { value: "50" } });
    expect(tail.rows).toBe(50);
    fireEvent.change(count, { target: { value: "100" } });
    expect(tail.rows).toBe(50);
    fireEvent.click(screen.getByText("Full log"));
    expect(details?.open).toBe(true);
    expect(details?.querySelector("pre")?.textContent).toBe(first + "line 26");
  });

  it("counts a blank first line when selecting the tail", async () => {
    const text = "\n" + Array.from({ length: 10 }, (_, index) => `line ${index + 1}`).join("\n");
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ text, offset: text.length }), { status: 200 }));
    render(<ProcessLogs baseUrl="http://localhost" port={8288} fetchImpl={fetchImpl} intervalMs={10000} />);

    const tail = screen.getByRole("textbox", { name: /log tail/i }) as HTMLTextAreaElement;
    await waitFor(() => expect(tail.value).toBe(text));
    fireEvent.change(screen.getByRole("combobox", { name: /lines/i }), { target: { value: "10" } });
    expect(tail.value).toBe(text.slice(1));
  });

  it("loads the process log and appends new output on refresh", async () => {
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ text: "startup\n", offset: 8 }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ text: "running\n", offset: 16 }), { status: 200 }));
    render(<ProcessLogs baseUrl="http://localhost" port={8288} fetchImpl={fetchImpl} intervalMs={20} />);

    const tail = screen.getByRole("textbox", { name: /log tail/i }) as HTMLTextAreaElement;
    await waitFor(() => expect(tail.value).toContain("startup"));
    await waitFor(() => expect(tail.value).toContain("running"));
    expect(fetchImpl).toHaveBeenNthCalledWith(1, "http://localhost:8288/status/logs?offset=0", expect.anything());
    expect(fetchImpl).toHaveBeenNthCalledWith(2, "http://localhost:8288/status/logs?offset=8", expect.anything());
  });

  it("shows a log request failure", async () => {
    const fetchImpl = vi.fn(async () => new Response("unavailable", { status: 503 }));
    render(<ProcessLogs baseUrl="http://localhost" port={8288} fetchImpl={fetchImpl} intervalMs={10000} />);

    expect((await screen.findByRole("alert")).textContent).toContain("503");
  });

  it("retains displayed logs and resumes from the last offset after a failed poll", async () => {
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ text: "startup\n", offset: 8 }), { status: 200 }))
      .mockResolvedValueOnce(new Response("unavailable", { status: 503 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ text: "recovered\n", offset: 18 }), { status: 200 }));
    render(<ProcessLogs baseUrl="http://localhost" port={8288} fetchImpl={fetchImpl} intervalMs={30} />);

    expect(await screen.findByRole("alert")).toBeTruthy();
    const tail = screen.getByRole("textbox", { name: /log tail/i }) as HTMLTextAreaElement;
    expect(tail.value).toBe("startup");
    await waitFor(() => expect(tail.value).toBe("startup\nrecovered"));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(fetchImpl).toHaveBeenNthCalledWith(3, "http://localhost:8288/status/logs?offset=8", expect.anything());
  });
});

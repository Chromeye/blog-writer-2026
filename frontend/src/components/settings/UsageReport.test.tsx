import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { UsageReport } from "./UsageReport";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

function renderReport(month?: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 0 } } });
  render(
    <QueryClientProvider client={qc}>
      <UsageReport month={month} />
    </QueryClientProvider>,
  );
}

describe("UsageReport", () => {
  it("requests the month and shows a row and the total", async () => {
    fetchMock.mockImplementation(async () =>
      Response.json({
        month: "2026-12",
        total_cost_usd: 1.23,
        models: [
          { model_id: "m1", label: "Model one", calls: 12, input_tokens: 12000, output_tokens: 3400, cost_usd: 1.23 },
        ],
      }),
    );
    renderReport("2026-12");
    const table = await screen.findByRole("table");
    const url = new URL((fetchMock.mock.calls[0][0] as Request).url);
    expect(url.pathname).toBe("/api/usage");
    expect(url.searchParams.get("month")).toBe("2026-12");
    expect(screen.getByLabelText("Month")).toHaveValue("2026-12");
    expect(screen.getByRole("columnheader", { name: "Input tokens" })).toBeInTheDocument();
    const rows = within(table).getAllByRole("row");
    expect(within(rows[1]).getByText("Model one")).toBeInTheDocument();
    expect(within(rows[1]).getByText("12 000")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Total")).toBeInTheDocument();
    expect(within(rows[2]).getByText("$1.23")).toBeInTheDocument();
  });

  it("says so when the month has no calls", async () => {
    fetchMock.mockImplementation(async () => Response.json({ month: "2026-11", total_cost_usd: 0, models: [] }));
    renderReport("2026-11");
    expect(await screen.findByText("No model calls this month.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("starts with no month (server render), then the current month, and fetches only then", async () => {
    fetchMock.mockImplementation(async () => Response.json({ month: "x", total_cost_usd: 0, models: [] }));
    const d = new Date();
    const now = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
    const { renderToString } = await import("react-dom/server");
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const html = renderToString(
      <QueryClientProvider client={qc}>
        <UsageReport />
      </QueryClientProvider>,
    );
    expect(html).not.toContain(now);
    expect(fetchMock).not.toHaveBeenCalled();
    renderReport();
    expect(await screen.findByText("No model calls this month.")).toBeInTheDocument();
    expect(screen.getByLabelText("Month")).toHaveValue(now);
    for (const [req] of fetchMock.mock.calls) {
      expect(new URL((req as Request).url).searchParams.get("month")).toBe(now);
    }
  });
});

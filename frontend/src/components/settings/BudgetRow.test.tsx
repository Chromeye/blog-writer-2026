import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { BudgetReport } from "@/api/types";
import { budgetOf } from "@/test/budget";
import { BudgetRow } from "./BudgetRow";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

function renderWith(b: BudgetReport) {
  fetchMock.mockImplementation(async () => Response.json(b));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <BudgetRow />
    </QueryClientProvider>,
  );
}

describe("BudgetRow", () => {
  it("shows spend against the cap and where it is set", async () => {
    renderWith(budgetOf("warning", 41.3, 50));
    expect(await screen.findByText("$41.30 of $50.00 this month")).toBeInTheDocument();
    expect(screen.getByText("Set by the administrator (MONTHLY_SPEND_CAP_USD)")).toBeInTheDocument();
  });

  it("says when no cap is set", async () => {
    renderWith(budgetOf("none", 3));
    expect(await screen.findByText("No monthly cap set")).toBeInTheDocument();
  });
});

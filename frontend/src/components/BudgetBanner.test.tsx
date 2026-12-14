import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { BudgetReport } from "@/api/types";
import { budgetOf } from "@/test/budget";
import { BudgetBanner } from "./BudgetBanner";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

function renderWith(b: BudgetReport) {
  fetchMock.mockImplementation(async () => Response.json(b));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={qc}>
      <BudgetBanner />
    </QueryClientProvider>,
  );
  return { view, qc };
}

describe("BudgetBanner", () => {
  it.each(["none", "ok"] as const)("shows nothing for %s", async (state) => {
    const { view } = renderWith(budgetOf(state, 10));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(view.container).toBeEmptyDOMElement();
  });

  it("warns at 80%", async () => {
    renderWith(budgetOf("warning", 41.3, 50));
    expect(
      await screen.findByText("80% of this month's budget used ($41.30 of $50.00)."),
    ).toBeInTheDocument();
    const url = new URL((fetchMock.mock.calls[0][0] as Request).url);
    expect(url.pathname).toBe("/api/budget");
  });

  it("says when the budget is reached", async () => {
    renderWith(budgetOf("reached", 50, 50));
    const text = await screen.findByText(
      "Monthly budget reached. Articles using cloud models are paused until next month; local-model articles still work.",
    );
    expect(text.closest('[role="status"]')).not.toBeNull();
  });
});

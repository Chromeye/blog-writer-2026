import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeSummary } from "@/test/factories";
import { ArticleRow, href } from "./ArticleRow";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => new Response(JSON.stringify({}), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
});

function renderRow(overrides = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ArticleRow article={makeSummary(overrides)} />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

describe("href", () => {
  it("completed goes to the view, others to the run screen", () => {
    expect(href(makeSummary({ id: "x", status: "completed" }))).toBe("/articles/x/view");
    expect(href(makeSummary({ id: "x", status: "researching" }))).toBe("/articles/x");
  });
});

describe("ArticleRow", () => {
  it("links a completed row to the view", () => {
    renderRow({ status: "completed", title: "Done one" });
    expect(screen.getByRole("link", { name: "Done one" })).toHaveAttribute("href", "/articles/a1/view");
  });

  it("links a researching row to the run screen", () => {
    renderRow({ status: "researching", title: "Busy one" });
    expect(screen.getByRole("link", { name: "Busy one" })).toHaveAttribute("href", "/articles/a1");
  });

  it("shows the meta line", () => {
    renderRow({ word_count: 2000, created_at: new Date(2026, 11, 7, 14, 2).toISOString() });
    expect(screen.getByText("07.12.2026 14:02 · Nick · 2 000 words · Streameye")).toBeInTheDocument();
  });

  it("adds the cost when above zero", () => {
    renderRow({ word_count: 2000, cost_usd: 0.42, created_at: new Date(2026, 11, 7, 14, 2).toISOString() });
    expect(
      screen.getByText("07.12.2026 14:02 · Nick · 2 000 words · Streameye · $0.42"),
    ).toBeInTheDocument();
  });

  it("row of an edited article offers keep previous version", () => {
    renderRow({ status: "editing", completed_at: "2026-12-09T10:00:00Z" });
    expect(screen.getByRole("button", { name: "Keep previous version" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Cancel article" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
  });

  it("a needs_input row shows Cancel article and an enabled Delete", () => {
    renderRow({ status: "needs_input", stage: 2, pending_kind: "plan_approval" });
    expect(screen.getByRole("button", { name: "Cancel article" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Delete" })).toBeEnabled();
  });

  it("a failed row shows Retry from last checkpoint", () => {
    renderRow({ status: "failed" });
    expect(screen.getByRole("button", { name: "Retry from last checkpoint" })).toBeEnabled();
  });

  it("Delete asks first and sends nothing", async () => {
    const user = renderRow({ status: "needs_input", pending_kind: "plan_approval" });
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText("Delete this article for everyone?")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("confirming Delete sends one DELETE", async () => {
    const user = renderRow({ status: "needs_input", pending_kind: "plan_approval" });
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getAllByRole("button", { name: "Delete" })[1]);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const req = fetchMock.mock.calls[0][0] as Request;
    expect(req.method).toBe("DELETE");
    expect(new URL(req.url).pathname).toBe("/api/articles/a1");
  });

  it("Keep sends nothing", async () => {
    const user = renderRow({ status: "needs_input", pending_kind: "plan_approval" });
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Keep" }));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the server's message under the row when an action fails", async () => {
    fetchMock.mockImplementation(
      async () => new Response(JSON.stringify({ detail: "Article is busy" }), { status: 409 }),
    );
    const user = renderRow({ status: "failed" });
    await user.click(screen.getByRole("button", { name: "Retry from last checkpoint" }));
    expect(await screen.findByText("Article is busy")).toBeInTheDocument();
  });
});


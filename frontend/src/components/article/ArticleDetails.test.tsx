import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Article, StepUsage } from "@/api/types";
import { makeArticle } from "@/test/factories";
import { ArticleDetails } from "./ArticleDetails";

const rows: StepUsage[] = [
  { role: "query_gen", model_id: "fast", calls: 9, input_tokens: 8100, output_tokens: 1900, cost_usd: 0 },
  { role: "analyser", model_id: "thinking", calls: 6, input_tokens: 96000, output_tokens: 7400, cost_usd: 0.41 },
  { role: "writer", model_id: "thinking", calls: 4, input_tokens: 41800, output_tokens: 9200, cost_usd: 0.26 },
  { role: "validator", model_id: "thinking", calls: 8, input_tokens: 31400, output_tokens: 2160, cost_usd: 0.17 },
];

const models = [
  { id: "thinking", label: "Cloud thinker", local: false, use_for: ["thinking"] },
  { id: "fast", label: "Local fast", local: true, use_for: ["fast"] },
];

const src = (n: number, score: number) => ({
  title: `Source ${n}`,
  url: `https://www.site${n}.example.com/p`,
  score,
});

const article = (o: Partial<Article> = {}) =>
  makeArticle({
    status: "completed",
    stage: 6,
    cost_usd: 0.84,
    input_tokens: 177300,
    output_tokens: 20660,
    word_count: 1839,
    research_round: 3,
    edit_round: 1,
    created_at: "2026-12-10T09:00:00Z",
    completed_at: "2026-12-10T09:14:00Z",
    updated_at: "2026-12-10T10:03:00Z",
    sources: [src(1, 0.91), src(2, 0.84), src(3, 0.79), src(4, 0.66), src(5, 0.61), src(6, 0.55)],
    article_md: [
      "Body [1] [2] [3].",
      "",
      "## Sources",
      "",
      "1. [Source 1](https://www.site1.example.com/p)",
      "2. [Source 3](https://www.site3.example.com/p)",
      "3. [Source 5](https://www.site5.example.com/p)",
    ].join("\n"),
    ...o,
  });

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (req: Request) => {
    const path = new URL(req.url).pathname;
    if (path === "/api/articles/a1/usage") return Response.json(rows);
    if (path === "/api/models") return Response.json(models);
    if (path === "/api/settings") return Response.json({ word_target: 2000 });
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
});

function renderDetails(a: Article = article()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrap = (x: Article) => (
    <QueryClientProvider client={qc}>
      <ArticleDetails article={x} />
    </QueryClientProvider>
  );
  const { rerender } = render(wrap(a));
  return Object.assign(userEvent.setup(), { rerender: (x: Article) => rerender(wrap(x)) });
}

const usageCalls = () =>
  fetchMock.mock.calls.filter((c) => new URL((c[0] as Request).url).pathname === "/api/articles/a1/usage").length;

describe("ArticleDetails", () => {
  it("shows the stat tiles", async () => {
    renderDetails();
    const tiles = screen.getByRole("list", { name: "Totals" });
    expect(within(tiles).getByText("$0.84")).toBeInTheDocument();
    expect(await within(tiles).findByText("27 model calls")).toBeInTheDocument();
    expect(within(tiles).getByText("197 960")).toBeInTheDocument();
    expect(within(tiles).getByText("177 300 in · 20 660 out")).toBeInTheDocument();
    expect(within(tiles).getByText("1 839")).toBeInTheDocument();
    expect(await within(tiles).findByText("words · current target 2 000")).toBeInTheDocument();
    expect(within(tiles).getByText("14 min")).toBeInTheDocument();
    // completed_at moves on every finished edit pass: the label says "latest".
    expect(within(tiles).getByText("start to latest completion")).toBeInTheDocument();
  });

  it("time is a dash before the first completion", () => {
    renderDetails(article({ completed_at: null, status: "writing" }));
    const time = screen.getByText("Time").parentElement!;
    expect(within(time).getByText("—")).toBeInTheDocument();
  });

  it("spend by step: a row per step with its label and model, total equal to cost_usd", async () => {
    renderDetails();
    const table = await screen.findByRole("table", { name: "Spend by step" });
    const bodyRows = within(table).getAllByRole("row").slice(1);
    expect(bodyRows).toHaveLength(5);
    expect(within(bodyRows[0]).getByText("Query generation")).toBeInTheDocument();
    expect(within(bodyRows[0]).getByText("Local fast · local")).toBeInTheDocument();
    expect(within(bodyRows[1]).getByText("Analyser (plan)")).toBeInTheDocument();
    expect(within(bodyRows[1]).getByText("Cloud thinker · cloud")).toBeInTheDocument();
    expect(within(bodyRows[1]).getByText("96 000 / 7 400")).toBeInTheDocument();
    expect(within(bodyRows[1]).getByText("$0.41")).toBeInTheDocument();
    const total = bodyRows[4];
    expect(within(total).getByText("Total")).toBeInTheDocument();
    expect(within(total).getByText("27")).toBeInTheDocument();
    expect(within(total).getByText("177 300 / 20 660")).toBeInTheDocument();
    expect(within(total).getByText("$0.84")).toBeInTheDocument();
  });

  it("refetches the spend by step when the article's cost changes", async () => {
    const view = renderDetails();
    await screen.findByRole("table", { name: "Spend by step" });
    expect(usageCalls()).toBe(1);
    view.rerender(article({ updated_at: "2026-12-10T10:04:00Z" }));
    expect(usageCalls()).toBe(1);
    view.rerender(article({ cost_usd: 0.9 }));
    await waitFor(() => expect(usageCalls()).toBe(2));
  });

  it("models with their local/cloud tag, and the run history", async () => {
    renderDetails();
    const m = screen.getByRole("region", { name: "Models" });
    expect(await within(m).findByText("Cloud thinker")).toBeInTheDocument();
    expect(within(m).getByText("cloud")).toBeInTheDocument();
    expect(within(m).getByText("Local fast")).toBeInTheDocument();
    expect(within(m).getByText("local")).toBeInTheDocument();
    const h = screen.getByRole("region", { name: "Run history" });
    expect(within(h).getByText("3 rounds")).toBeInTheDocument();
    expect(within(h).getByText("Last completed")).toBeInTheDocument();
    expect(within(h).queryByText("Completed")).not.toBeInTheDocument();
    expect(within(h).getByText("1")).toBeInTheDocument();
  });

  it("sources: [n] when cited, domain and relevance, Cited only filter", async () => {
    const user = renderDetails();
    const s = screen.getByRole("region", { name: "Sources" });
    expect(within(s).getByText("6 researched · 3 cited")).toBeInTheDocument();
    let items = within(s).getAllByRole("listitem");
    expect(items).toHaveLength(6);
    expect(within(items[0]).getByText("[1]")).toBeInTheDocument();
    expect(within(items[0]).getByText("site1.example.com · relevance 0.91")).toBeInTheDocument();
    expect(within(items[1]).getByText("–")).toBeInTheDocument();
    expect(within(items[0]).getByText("cited, source 1")).toHaveClass("sr-only");
    expect(within(items[1]).getByText("not cited")).toHaveClass("sr-only");
    expect(within(items[2]).getByText("[2]")).toBeInTheDocument();
    expect(within(items[0]).getByRole("link", { name: "Source 1" })).toHaveAttribute(
      "href",
      "https://www.site1.example.com/p",
    );
    await user.click(within(s).getByRole("checkbox", { name: "Cited only" }));
    items = within(s).getAllByRole("listitem");
    expect(items.map((i) => within(i).getByRole("link").textContent)).toEqual([
      "Source 1",
      "Source 3",
      "Source 5",
    ]);
  });

  it("does not link a source with an unsafe URL", () => {
    renderDetails(article({ sources: [{ title: "Evil", url: "javascript:alert(1)", score: 1 }] }));
    expect(screen.getByText("Evil")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Evil" })).not.toBeInTheDocument();
  });
});

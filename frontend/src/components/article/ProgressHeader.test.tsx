import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Article } from "@/api/types";
import { makeArticle } from "@/test/factories";
import { metaResponse } from "@/test/meta";
import { LiveProgress } from "./LiveProgress";
import { ProgressHeader, RunDetails } from "./ProgressHeader";

const usageRows = [
  { role: "query_gen", model_id: "fast", calls: 3, input_tokens: 1000, output_tokens: 100, cost_usd: 0 },
  { role: "analyser", model_id: "thinking", calls: 2, input_tokens: 11345, output_tokens: 4467, cost_usd: 0.12 },
];

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (req: Request) => metaResponse(req, usageRows) ?? new Response("{}", { status: 200 })),
  );
});

function renderDetails(overrides: Partial<Article> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <RunDetails article={makeArticle(overrides)} />
    </QueryClientProvider>,
  );
}

function renderHeader(overrides = {}, inFlight = false) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ProgressHeader article={makeArticle(overrides)} inFlight={inFlight} run={(p) => p} />
    </QueryClientProvider>,
  );
}

describe("ProgressHeader", () => {
  it("shows title, fact pills and started date", async () => {
    renderHeader({
      title: "My title",
      cost_usd: 0.12,
      input_tokens: 12345,
      output_tokens: 4567,
      sources: [
        { title: "A", url: "https://a.example.com/", score: 0.9 },
        { title: "B", url: "https://b.example.com/", score: 0.8 },
      ],
      created_at: new Date(2026, 11, 7, 14, 2).toISOString(),
    });
    expect(screen.getByRole("heading", { level: 1, name: "My title" })).toBeInTheDocument();
    const pills = within(screen.getByRole("list", { name: "Run facts" })).getAllByRole("listitem");
    // formatInt groups digits with a no-break space.
    expect(pills.map((p) => p.textContent?.replace(/\u00a0/g, " "))).toEqual([
      "$0.12 so far",
      "12 345 in · 4 567 out tokens",
      "2 sources",
      "Thinking: thinking · Fast: fast",
    ]);
    // Model labels replace the ids once /api/models has answered.
    expect(await within(pills[3]).findByText("Thinking: Cloud thinker · Fast: Local fast")).toBeInTheDocument();
    expect(screen.getByText("Started 07.12.2026 14:02")).toBeInTheDocument();
  });

  it("failed with completed_at: Keep previous version is primary, Retry secondary", () => {
    renderHeader({ status: "failed", failed_stage: 3, completed_at: "2026-12-10T10:00:00Z" });
    const keep = screen.getByRole("button", { name: "Keep previous version" });
    const retry = screen.getByRole("button", { name: "Retry from last checkpoint" });
    expect(keep.className).toContain("bg-action");
    expect(retry.className.split(/\s+/)).not.toContain("bg-action");
    expect(keep.className.split(/\s+/)).toContain("bg-action");
    expect(retry.className).toContain("border-border-input");
  });

  it("stage bar follows failed_stage", () => {
    renderHeader({ status: "failed", stage: 3, failed_stage: 4 });
    const items = within(screen.getByRole("list", { name: "Stages" })).getAllByRole("listitem");
    expect(items[3]).toHaveAttribute("data-state", "failed");
    expect(items[3]).toHaveAttribute("aria-current", "step");
    expect(items[2]).toHaveAttribute("data-state", "done");
  });

  it("researching: Cancel article and a disabled Delete", () => {
    renderHeader({ status: "researching" });
    expect(screen.getByRole("button", { name: "Cancel article" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
  });

  it("completed: download and view links", () => {
    renderHeader({
      status: "completed",
      stage: 6,
      article_md: "# hi",
      completed_at: "2026-12-10T10:00:00Z",
    });
    expect(screen.getByRole("link", { name: "Download .md" })).toHaveAttribute(
      "href",
      expect.stringContaining("/api/articles/a1/export.md"),
    );
    expect(screen.getByRole("link", { name: "Open in Article View" })).toHaveAttribute(
      "href",
      "/articles/a1/view",
    );
    expect(screen.getByText(/^Completed /)).toBeInTheDocument();
  });

  it("cancelled with text: Download .md, no Article View link", () => {
    renderHeader({ status: "cancelled", article_md: "# Some text", word_count: 3 });
    expect(screen.getByRole("link", { name: "Download .md" })).toHaveAttribute(
      "href",
      "http://api.test/api/articles/a1/export.md",
    );
    expect(screen.queryByRole("link", { name: "Open in Article View" })).toBeNull();
  });

  it("cancelled without text: no Download", () => {
    renderHeader({ status: "cancelled" });
    expect(screen.queryByRole("link", { name: "Download .md" })).toBeNull();
  });

  it("needs_input shows a Paused line", () => {
    renderHeader({ status: "needs_input", stage: 2 });
    expect(screen.getByText(/^Paused /)).toBeInTheDocument();
  });
});

describe("RunDetails", () => {
  it("lists the sources found so far, open, linking only http(s) URLs", () => {
    renderDetails({
      status: "researching",
      sources: [
        { title: "Good", url: "https://www.news.example.com/a", score: 0.912 },
        { title: "Evil", url: "javascript:alert(1)", score: 1 },
      ],
    });
    const summary = screen.getByText("Sources found so far (2)");
    const details = summary.closest("details")!;
    expect(details).toHaveAttribute("open");
    const link = within(details).getByRole("link", { name: "Good" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
    expect(within(details).getByText("news.example.com · 0.91")).toBeInTheDocument();
    expect(within(details).getByText("Evil")).toBeInTheDocument();
    expect(within(details).queryByRole("link", { name: "Evil" })).not.toBeInTheDocument();
  });

  it("has no sources block before any source is found", () => {
    renderDetails({ status: "researching", sources: [] });
    expect(screen.queryByText(/Sources found so far/)).not.toBeInTheDocument();
  });

  it("spend by step: collapsed, with the live table inside", async () => {
    renderDetails({ status: "writing", cost_usd: 0.12 });
    const details = screen.getByText("Spend by step").closest("details")!;
    expect(details).not.toHaveAttribute("open");
    const table = await within(details).findByRole("table", { name: "Spend by step", hidden: true });
    expect(within(table).getByText("Analyser (plan)")).toBeInTheDocument();
    expect(within(table).getByText("Total")).toBeInTheDocument();
  });
});

describe("LiveProgress", () => {
  it("does not list the sources (the header's Sources block does)", () => {
    render(
      <LiveProgress
        article={makeArticle({
          status: "researching",
          sources: [{ title: "Src one", url: "https://example.com/a", score: 0.9 }],
        })}
        progress={[]}
      />,
    );
    expect(screen.queryByText("Src one")).not.toBeInTheDocument();
  });

  it("is hidden when not busy", () => {
    const { container } = render(
      <LiveProgress article={makeArticle({ status: "completed" })} progress={["x"]} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the note and the last 5 lines when busy", () => {
    render(
      <LiveProgress
        article={makeArticle({ status: "writing", progress_note: "Drafting" })}
        progress={["l1", "l2", "l3", "l4", "l5", "l6", "l7"]}
      />,
    );
    expect(screen.getByText("Drafting")).toBeInTheDocument();
    expect(screen.queryByText("l2")).not.toBeInTheDocument();
    expect(screen.getByText("l3")).toBeInTheDocument();
    expect(screen.getByText("l7")).toBeInTheDocument();
  });

  it("falls back to the badge text", () => {
    render(<LiveProgress article={makeArticle({ status: "researching" })} progress={[]} />);
    expect(screen.getByText("Researching topic…")).toBeInTheDocument();
  });
});

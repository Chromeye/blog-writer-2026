import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeArticle } from "@/test/factories";
import { LiveProgress } from "./LiveProgress";
import { ProgressHeader } from "./ProgressHeader";

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200 })));
});

function renderHeader(overrides = {}, inFlight = false) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ProgressHeader article={makeArticle(overrides)} inFlight={inFlight} run={(p) => p} />
    </QueryClientProvider>,
  );
}

describe("ProgressHeader", () => {
  it("shows title, spend line and started date", () => {
    renderHeader({
      title: "My title",
      cost_usd: 0.12,
      input_tokens: 12345,
      output_tokens: 4567,
      created_at: new Date(2026, 11, 7, 14, 2).toISOString(),
    });
    expect(screen.getByRole("heading", { level: 1, name: "My title" })).toBeInTheDocument();
    expect(
      screen.getByText("Spend $0.12 · 12 345 in / 4 567 out tokens · thinking / fast"),
    ).toBeInTheDocument();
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
    const items = screen.getAllByRole("listitem");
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

  it("needs_input shows a Paused line", () => {
    renderHeader({ status: "needs_input", stage: 2 });
    expect(screen.getByText(/^Paused /)).toBeInTheDocument();
  });
});

describe("LiveProgress", () => {
  it("links only http(s) sources", () => {
    render(
      <LiveProgress
        article={makeArticle({
          status: "researching",
          sources: [
            { title: "Good", url: "https://example.com/a", score: 1 },
            { title: "Evil", url: "javascript:alert(1)", score: 1 },
          ],
        })}
        progress={[]}
      />,
    );
    expect(screen.getByRole("link", { name: "Good" })).toBeInTheDocument();
    expect(screen.getByText("Evil")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Evil" })).not.toBeInTheDocument();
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

  it("falls back to the badge text and lists sources while researching", () => {
    render(
      <LiveProgress
        article={makeArticle({
          status: "researching",
          sources: [{ title: "Src one", url: "https://example.com/a", score: 0.9 }],
        })}
        progress={[]}
      />,
    );
    expect(screen.getByText("Researching topic…")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Src one" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });
});

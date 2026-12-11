import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Article, ChatMessage, Question } from "@/api/types";
import { makeArticle, makeMessage } from "@/test/factories";
import { ProgressBody } from "./ProgressBody";

function show(overrides: Partial<Article>, messages: ChatMessage[] = []) {
  return render(<ProgressBody article={makeArticle(overrides)} messages={messages} />);
}

function q(kind: Question["kind"], details: object, message = "Question text"): Article["pending_interrupt"] {
  return { kind, stage: 1, message, options: [], details } as unknown as Article["pending_interrupt"];
}

describe("ProgressBody", () => {
  it("plan_approval shows the plan with its counts", () => {
    show({
      status: "needs_input",
      pending_interrupt: q("plan_approval", {
        plan: "## The outline\n\nPoint one",
        draft: 2,
        sources: 9,
        word_target: 2000,
      }),
    });
    expect(screen.getByRole("heading", { name: "Plan", level: 2 })).toBeInTheDocument();
    expect(screen.getByText("Draft 2 · 9 sources · target 2 000 words")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The outline" })).toBeInTheDocument();
  });

  it("no_relevant_results lists queries and best results", () => {
    show({
      status: "needs_input",
      pending_interrupt: q(
        "no_relevant_results",
        {
          cutoff: 0.5,
          total_results: 4,
          queries: ["av1 royalties", "codec licensing"],
          best: [
            { title: "A good page", url: "https://example.com/a", score: 0.42 },
            { title: "Odd page", url: "javascript:alert(1)", score: 0.3 },
          ],
        },
        "Nothing relevant found",
      ),
    });
    expect(screen.getByText("Nothing relevant found")).toBeInTheDocument();
    expect(screen.getByText("av1 royalties")).toBeInTheDocument();
    expect(screen.getByText("codec licensing")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "A good page" })).toHaveAttribute("href", "https://example.com/a");
    expect(screen.getByText("0.42")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Odd page" })).toBeNull();
    expect(screen.getByText("Odd page")).toBeInTheDocument();
  });

  it("all_walled lists queries and walled urls", () => {
    show({
      status: "needs_input",
      pending_interrupt: q("all_walled", { queries: ["q one"], urls: ["https://walled.example/x"] }, "All walled"),
    });
    expect(screen.getByText("All walled")).toBeInTheDocument();
    expect(screen.getByText("q one")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "https://walled.example/x" })).toBeInTheDocument();
  });

  it("no_queries shows the banner only", () => {
    show({ status: "needs_input", pending_interrupt: q("no_queries", {}, "No queries") });
    expect(screen.getByText("No queries")).toBeInTheDocument();
    expect(screen.queryByRole("heading")).toBeNull();
  });

  it("max_cycles lists the open questions", () => {
    show({
      status: "needs_input",
      pending_interrupt: q("max_cycles", { rounds: 3, questions: ["Who pays?", "When?"] }, "Max cycles"),
    });
    expect(screen.getByText("Max cycles")).toBeInTheDocument();
    expect(screen.getByText("Open questions")).toBeInTheDocument();
    expect(screen.getByText("Who pays?")).toBeInTheDocument();
  });

  it("empty_output shows the message and the plan when there is one", () => {
    show({
      status: "needs_input",
      plan_md: "## Plan heading",
      pending_interrupt: q("empty_output", {}, "The model returned nothing"),
    });
    expect(screen.getByText("The model returned nothing")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Plan heading" })).toBeInTheDocument();
  });

  it("validator_empty shows plan, last draft and hides empty feedback", () => {
    const { unmount } = show({
      status: "needs_input",
      plan_md: "## Plan heading",
      pending_interrupt: q("validator_empty", { draft: "# Draft text", feedback: "" }, "Validator gave nothing"),
    });
    expect(screen.getByText("Validator gave nothing")).toBeInTheDocument();
    expect(screen.getByText("Last draft")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Draft text" })).toBeInTheDocument();
    expect(screen.queryByText("Feedback so far")).toBeNull();
    unmount();
    show({
      status: "needs_input",
      pending_interrupt: q("validator_empty", { draft: "d", feedback: "Shorten it" }),
    });
    expect(screen.getByText("Feedback so far")).toBeInTheDocument();
    expect(screen.getByText("Shorten it")).toBeInTheDocument();
  });

  it("completed shows the banner, link, feedback box and article", () => {
    show({
      id: "z9",
      status: "completed",
      word_count: 1234,
      article_md: "# The article",
      plan_md: "## Approved plan",
      pending_interrupt: q("finished", { reached_max_feedbacks: true, last_validator_feedback: "Tighten intro" }),
    });
    expect(
      screen.getByText("Completed · 1 234 words · validator stopped at the feedback limit"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in Article View" })).toHaveAttribute("href", "/articles/z9/view");
    expect(screen.getByText("Last validator feedback (not applied)")).toBeInTheDocument();
    expect(screen.getByText("Tighten intro")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The article" })).toBeInTheDocument();
  });

  it("completed without a feedback limit or feedback is plain", () => {
    show({
      status: "completed",
      word_count: 900,
      article_md: "# A",
      pending_interrupt: q("finished", { reached_max_feedbacks: false, last_validator_feedback: "" }),
    });
    expect(screen.getByText("Completed · 900 words")).toBeInTheDocument();
    expect(screen.queryByText("Last validator feedback (not applied)")).toBeNull();
  });

  it("writing shows the draft and the feedback", () => {
    show({ status: "validating", article_md: "# Draft so far", last_feedback_md: "Needs sources", plan_md: "## P" });
    expect(screen.getByRole("heading", { name: "Draft so far" })).toBeInTheDocument();
    expect(screen.getByText("Needs sources")).toBeInTheDocument();
  });

  it("writing with no draft yet shows no draft section", () => {
    show({ status: "writing" });
    expect(screen.queryByText("Draft")).toBeNull();
  });

  it("failed shows the stage, error and hint, and no buttons", () => {
    show({ status: "failed", failed_stage: 3, error: "Boom", stage: 3 });
    expect(screen.getByText("Failed at Writing the article")).toBeInTheDocument();
    expect(screen.getByText("Boom")).toBeInTheDocument();
    expect(screen.getByText("Use Retry from last checkpoint above.")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("failed after completion points to Keep previous version", () => {
    show({ status: "failed", failed_stage: 4, completed_at: "2026-12-10T10:00:00Z" });
    expect(screen.getByText("Use Keep previous version above.")).toBeInTheDocument();
  });

  const lost = [
    makeMessage({ id: 1, role: "agent" }),
    makeMessage({ id: 2, role: "user" }),
    makeMessage({ id: 3, role: "system", text: "Failed at Approve plan: Boom" }),
  ];

  it("failed with an unapplied reply says so", () => {
    show({ status: "failed", failed_stage: 2 }, lost);
    expect(
      screen.getByText("If your last reply wasn't applied, Retry will ask the question again."),
    ).toBeInTheDocument();
  });

  it("failed after completion with an unapplied reply also names Keep previous version", () => {
    show({ status: "failed", failed_stage: 4, completed_at: "2026-12-10T10:00:00Z" }, lost);
    expect(
      screen.getByText(
        "If your last reply wasn't applied, use Retry to be asked again, or Keep previous version.",
      ),
    ).toBeInTheDocument();
  });

  it("cancelled shows its banner", () => {
    show({ status: "cancelled" });
    expect(screen.getByText("This article was cancelled.")).toBeInTheDocument();
  });

  it("researching shows nothing extra without a plan", () => {
    const { container } = show({ status: "researching" });
    expect(container).toBeEmptyDOMElement();
  });
});

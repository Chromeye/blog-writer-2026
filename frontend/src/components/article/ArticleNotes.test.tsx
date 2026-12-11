import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Article } from "@/api/types";
import { makeArticle } from "@/test/factories";
import { ArticleNotes } from "./ArticleNotes";

const finished = (reached: boolean) => ({
  kind: "finished" as const,
  stage: 6,
  message: "Done.",
  options: [],
  details: { reached_max_feedbacks: reached, last_validator_feedback: "" },
});

const article = (o: Partial<Article>) =>
  makeArticle({ status: "completed", stage: 6, article_md: "# T\n\nBody", ...o } as Partial<Article>);

const details = (name: string) => screen.getByText(name).closest("details") as HTMLDetailsElement;

describe("ArticleNotes", () => {
  it("renders nothing when there is no plan and no kept feedback", () => {
    const { container } = render(<ArticleNotes article={article({})} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the plan and the feedback as closed panels that open on click", async () => {
    const user = userEvent.setup();
    render(
      <ArticleNotes
        article={article({ plan_md: "## Outline", kept_feedback_md: "- add a link", pending_interrupt: finished(false) })}
      />,
    );
    const plan = details("Approved plan");
    const feedback = details("Last validator feedback (applied)");
    expect(plan.open).toBe(false);
    expect(feedback.open).toBe(false);
    await user.click(screen.getByText("Approved plan"));
    expect(plan.open).toBe(true);
    expect(screen.getByRole("heading", { name: "Outline" })).toBeVisible();
    await user.click(screen.getByText("Last validator feedback (applied)"));
    expect(screen.getByText("- add a link")).toBeVisible();
  });

  it("hides an empty panel", () => {
    render(<ArticleNotes article={article({ plan_md: "## Outline" })} />);
    expect(screen.getByText("Approved plan")).toBeInTheDocument();
    expect(screen.queryByText("Last validator feedback")).not.toBeInTheDocument();
  });

  it("marks the feedback applied when the validator passed", () => {
    render(<ArticleNotes article={article({ kept_feedback_md: "- fix", pending_interrupt: finished(false) })} />);
    expect(screen.getByText("Last validator feedback (applied)")).toBeInTheDocument();
  });

  it("marks the feedback not applied when the validator stopped at the limit", () => {
    render(<ArticleNotes article={article({ kept_feedback_md: "- fix", pending_interrupt: finished(true) })} />);
    expect(screen.getByText("Last validator feedback (not applied)")).toBeInTheDocument();
  });

  it("adds no mark while there is no finished question", () => {
    render(
      <ArticleNotes article={article({ status: "editing", kept_feedback_md: "- fix", pending_interrupt: null })} />,
    );
    expect(screen.getByText("Last validator feedback")).toBeInTheDocument();
  });

  it("shows no empty feedback panel when an older API sends no kept_feedback_md", () => {
    const a = article({ plan_md: "## Outline" }) as Partial<Article>;
    delete a.kept_feedback_md;
    render(<ArticleNotes article={a as Article} />);
    expect(screen.queryByText("Last validator feedback")).not.toBeInTheDocument();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Article, ChatMessage } from "@/api/types";
import { useArticleInFlight } from "@/hooks/useArticleInFlight";
import { budgetOf } from "@/test/budget";
import { makeArticle, makeMessage } from "@/test/factories";
import { testModels } from "@/test/meta";
import { ChatPanel } from "./ChatPanel";

const fetchMock = vi.fn();
let replyResponse: () => Promise<Response>;

beforeEach(() => {
  fetchMock.mockReset();
  localStorage.clear();
  localStorage.setItem("blogAgent.author", "Nick");
  replyResponse = async () => new Response(JSON.stringify(makeArticle()), { status: 200 });
  fetchMock.mockImplementation(() => replyResponse());
  vi.stubGlobal("fetch", fetchMock);
});

function Harness({ article, messages }: { article: Article; messages: ChatMessage[] }) {
  const { inFlight, run } = useArticleInFlight(article.id);
  return <ChatPanel article={article} messages={messages} inFlight={inFlight} run={run} />;
}

function renderChat(article: Article, messages: ChatMessage[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <Harness article={article} messages={messages} />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

const posts = () => fetchMock.mock.calls.filter((c) => (c[0] as Request).method === "POST");
const lastBody = async () => (posts().at(-1)![0] as Request).clone().json();

const planQuestion = {
  kind: "plan_approval",
  stage: 2,
  message: "The plan is ready.",
  options: [
    { id: "approve", label: "Approve plan", primary: true },
    { id: "cancel", label: "Cancel article" },
  ],
  details: { plan: "# Plan", draft: 1, sources: 3, word_target: 2000 },
};
const noRelevant = {
  kind: "no_relevant_results",
  stage: 1,
  message: "Only 1 of 14 results scored above the cutoff.",
  options: [
    { id: "change_topic", label: "Change topic and retry", primary: true, needs_text: true },
    { id: "retry", label: "Retry" },
    { id: "lower_cutoff", label: "Lower the relevance cutoff and retry" },
    { id: "cancel", label: "Cancel" },
  ],
  details: { cutoff: 0.5, total_results: 14, best: [], queries: [] },
};

function planArticle() {
  return makeArticle({ status: "needs_input", pending_interrupt: planQuestion as never });
}
function planMessages() {
  return [makeMessage({ id: 1, role: "agent", text: "The plan is ready.", options: planQuestion.options })];
}
function noRelevantArticle() {
  return makeArticle({ status: "needs_input", pending_interrupt: noRelevant as never });
}
function noRelevantMessages() {
  return [makeMessage({ id: 1, role: "agent", text: noRelevant.message, options: noRelevant.options })];
}

describe("ChatPanel", () => {
  it("renders agent, user and system bubbles in id order", () => {
    renderChat(
      makeArticle({ status: "completed" }),
      [
        makeMessage({ id: 3, role: "system", text: "Article completed" }),
        makeMessage({ id: 2, role: "user", author: "Nick", text: "Looks good" }),
        makeMessage({ id: 1, role: "agent", text: "Hi there" }),
      ],
    );
    const texts = ["Hi there", "Looks good", "Article completed"].map((t) => screen.getByText(t));
    expect(texts[0].compareDocumentPosition(texts[1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(texts[1].compareDocumentPosition(texts[2]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText("AGENT")).toBeInTheDocument();
    expect(screen.getByText("NICK")).toBeInTheDocument();
  });

  it("sends one reply on a double click", async () => {
    let finish!: () => void;
    replyResponse = () =>
      new Promise<Response>((res) => (finish = () => res(new Response(JSON.stringify(makeArticle()), { status: 200 }))));
    const user = renderChat(planArticle(), planMessages());
    await user.dblClick(screen.getByRole("button", { name: "Approve plan" }));
    finish();
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await lastBody()).toEqual({ option: "approve", author: "Nick" });
    expect((posts()[0][0] as Request).url).toContain("/api/articles/a1/reply");
  });

  it("shows Approve plan and never Cancel", () => {
    renderChat(planArticle(), planMessages());
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /cancel/i })).not.toBeInTheDocument();
  });

  it("arms an option that needs text, then sends option and text", async () => {
    const user = renderChat(noRelevantArticle(), noRelevantMessages());
    await user.click(screen.getByRole("button", { name: "Change topic and retry…" }));
    expect(posts()).toHaveLength(0);
    expect(screen.getByPlaceholderText("New topic…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change topic and retry…" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(posts()).toHaveLength(0);
    await user.type(screen.getByLabelText("Reply"), "AV1 licensing{Enter}");
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await lastBody()).toEqual({ option: "change_topic", text: "AV1 licensing", author: "Nick" });
    await waitFor(() => expect(screen.getByLabelText("Reply")).toHaveValue(""));
  });

  it("disarms with the chip's ×", async () => {
    const user = renderChat(noRelevantArticle(), noRelevantMessages());
    await user.click(screen.getByRole("button", { name: "Change topic and retry…" }));
    await user.click(screen.getByRole("button", { name: "Stop: Change topic and retry" }));
    expect(screen.getByPlaceholderText("Reply…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Stop:/ })).not.toBeInTheDocument();
  });

  it("posts free text on a finished article without an option", async () => {
    const q = { kind: "finished", stage: 6, message: "Done", options: [], details: { reached_max_feedbacks: false, last_validator_feedback: "" } };
    const user = renderChat(
      makeArticle({ status: "completed", pending_interrupt: q as never, completed_at: "2026-12-10T10:00:00Z" }),
      [makeMessage({ id: 1, role: "agent", text: "Done" })],
    );
    await user.type(screen.getByPlaceholderText("Tell me what to change…"), "Shorter intro");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await lastBody()).toEqual({ text: "Shorter intro", author: "Nick" });
  });

  it("offers Review with the agent on a finished article", async () => {
    const q = {
      kind: "finished",
      stage: 6,
      message: "Done",
      options: [{ id: "agent_review", label: "Review with the agent" }],
      details: { reached_max_feedbacks: false, last_validator_feedback: "" },
    };
    const user = renderChat(
      makeArticle({ status: "completed", pending_interrupt: q as never, completed_at: "2026-12-10T10:00:00Z" }),
      [makeMessage({ id: 1, role: "agent", text: "Done" })],
    );
    await user.click(screen.getByRole("button", { name: "Review with the agent" }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(await lastBody()).toMatchObject({ option: "agent_review" });
  });

  it("hides Review with the agent while an edit pass runs", () => {
    renderChat(
      makeArticle({ status: "editing", pending_interrupt: null, completed_at: "2026-12-10T10:00:00Z" }),
      [makeMessage({ id: 1, role: "agent", text: "Done" })],
    );
    expect(screen.queryByRole("button", { name: "Review with the agent" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Reply")).toBeDisabled();
  });

  it("locks the box and shows the hint while researching", () => {
    renderChat(makeArticle({ status: "researching", progress_note: "Reading sources" }), [
      makeMessage({ id: 1, role: "user", author: "Nick", text: "go" }),
    ]);
    expect(screen.getByLabelText("Reply")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.getByText("The agent is working. You can reply when it asks.")).toBeInTheDocument();
    expect(screen.getByText("Reading sources")).toBeInTheDocument();
  });

  it("shows a 409's detail and keeps the typed text", async () => {
    replyResponse = async () => new Response(JSON.stringify({ detail: "Article is busy" }), { status: 409 });
    const user = renderChat(planArticle(), planMessages());
    await user.type(screen.getByLabelText("Reply"), "More detail please{Enter}");
    expect(await screen.findByText("Article is busy")).toBeInTheDocument();
    expect(screen.getByLabelText("Reply")).toHaveValue("More detail please");
  });

  it("shows what was chosen under the user's message", () => {
    renderChat(
      makeArticle({ status: "researching" }),
      [
        makeMessage({ id: 1, role: "agent", text: "How?", options: noRelevant.options }),
        makeMessage({ id: 2, role: "user", author: "Nick", text: "AV1", chosen_option: "change_topic" }),
      ],
    );
    expect(screen.getByText("→ Change topic and retry")).toBeInTheDocument();
  });

  it("shows no buttons on past agent messages", () => {
    renderChat(noRelevantArticle(), [
      makeMessage({ id: 1, role: "agent", text: "Old question", options: noRelevant.options }),
      makeMessage({ id: 2, role: "agent", text: "New question", options: noRelevant.options }),
    ]);
    expect(screen.getAllByRole("button", { name: "Retry" })).toHaveLength(1);
  });

  it("hides Retry without thinking when the writer failed", () => {
    const q = {
      kind: "empty_output",
      stage: 3,
      message: "The writer returned nothing.",
      retry_node: "write",
      options: [
        { id: "retry", label: "Retry", primary: true },
        { id: "retry_no_thinking", label: "Retry without thinking" },
        { id: "cancel", label: "Cancel" },
      ],
      details: {},
    };
    renderChat(makeArticle({ status: "needs_input", pending_interrupt: q as never }), [
      makeMessage({ id: 1, role: "agent", text: q.message, options: q.options }),
    ]);
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry without thinking" })).not.toBeInTheDocument();
  });

  it("keeps the options present but disabled while a reply is in flight, enabled again after a failure", async () => {
    let finish!: (r: Response) => void;
    replyResponse = () => new Promise<Response>((res) => (finish = res));
    const user = renderChat(noRelevantArticle(), noRelevantMessages());
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(screen.getByRole("button", { name: "Retry" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Change topic and retry…" })).toBeDisabled();
    expect(screen.queryByText("The agent is working. You can reply when it asks.")).not.toBeInTheDocument();
    finish(new Response(JSON.stringify({ detail: "Nope" }), { status: 409 }));
    expect(await screen.findByText("Nope")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeEnabled();
  });

  it("returns focus to the reply box after a failed send", async () => {
    replyResponse = async () => new Response(JSON.stringify({ detail: "Nope" }), { status: 409 });
    const user = renderChat(planArticle(), planMessages());
    await user.type(screen.getByLabelText("Reply"), "Tweak it{Enter}");
    expect(await screen.findByText("Nope")).toBeInTheDocument();
    expect(screen.getByLabelText("Reply")).toHaveFocus();
  });

  it("drops an arming when the question changes", async () => {
    const qc = new QueryClient();
    const ui = (a: Article, m: ChatMessage[]) => (
      <QueryClientProvider client={qc}>
        <Harness article={a} messages={m} />
      </QueryClientProvider>
    );
    const user = userEvent.setup();
    const { rerender } = render(ui(noRelevantArticle(), noRelevantMessages()));
    await user.click(screen.getByRole("button", { name: "Change topic and retry…" }));
    expect(screen.getByPlaceholderText("New topic…")).toBeInTheDocument();
    const q2 = { ...noRelevant, kind: "no_queries" };
    rerender(
      ui(makeArticle({ status: "needs_input", pending_interrupt: q2 as never }), [
        makeMessage({ id: 5, role: "agent", text: "Again", options: q2.options }),
      ]),
    );
    expect(screen.getByPlaceholderText("Reply…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Stop:/ })).not.toBeInTheDocument();
  });
});

describe("ChatPanel at the monthly cap", () => {
  const BLOCKED = "Monthly budget reached. Articles using only local models still work.";

  function withBudget(state: "reached" | "warning") {
    fetchMock.mockImplementation(async (req: Request) => {
      const path = new URL(req.url).pathname;
      if (path === "/api/budget") return Response.json(budgetOf(state, 50, 50));
      if (path === "/api/models") return Response.json(testModels);
      return replyResponse();
    });
  }

  it("locks the options and the reply box for a paid article", async () => {
    withBudget("reached");
    renderChat(noRelevantArticle(), noRelevantMessages());
    expect(await screen.findByText(BLOCKED)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Change topic and retry/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Lower the relevance cutoff and retry" })).toBeDisabled();
    expect(screen.getByRole("textbox")).toBeDisabled();
  });

  it("leaves a local-model article alone", async () => {
    withBudget("reached");
    renderChat(makeArticle({ ...noRelevantArticle(), thinking_model: "fast" }), noRelevantMessages());
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2));
    expect(screen.queryByText(BLOCKED)).toBeNull();
    expect(screen.getByRole("button", { name: "Retry" })).toBeEnabled();
  });

  it("keeps Finish the article as is, which calls no model", async () => {
    withBudget("reached");
    const q = {
      kind: "validator_empty",
      stage: 5,
      message: "The validator returned nothing.",
      options: [
        { id: "retry_no_thinking", label: "Retry without thinking", primary: true },
        { id: "override", label: "Override with my feedback", needs_text: true },
        { id: "finish", label: "Finish the article as is" },
      ],
      details: {},
    };
    renderChat(
      makeArticle({ status: "needs_input", pending_interrupt: q as never }),
      [makeMessage({ id: 1, role: "agent", text: q.message, options: q.options })],
    );
    expect(await screen.findByText(BLOCKED)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Finish the article as is" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Retry without thinking" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Override with my feedback/ })).toBeDisabled();
  });

  it("changes nothing at the 80% warning", async () => {
    withBudget("warning");
    renderChat(noRelevantArticle(), noRelevantMessages());
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2));
    expect(screen.queryByText(BLOCKED)).toBeNull();
    expect(screen.getByRole("button", { name: "Retry" })).toBeEnabled();
    expect(screen.getByRole("textbox")).toBeEnabled();
  });
});

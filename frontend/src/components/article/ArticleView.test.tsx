import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Article, ArticleDetail, ChatMessage } from "@/api/types";
import { FakeEventSource } from "@/test/FakeEventSource";
import { metaResponse } from "@/test/meta";
import { makeArticle, makeMessage } from "@/test/factories";
import { ArticleView } from "./ArticleView";

const fetchMock = vi.fn();
let loadResponse: () => Response;

const detail = (article: Article, messages: ChatMessage[] = []): ArticleDetail => ({ article, messages });

const finishedQuestion = {
  kind: "finished",
  stage: 6,
  message: "The article is completed. Tell me what to change.",
  options: [],
  details: {},
};

const completed = (o: Partial<Article> = {}) =>
  makeArticle({
    title: "Streaming in 2027",
    status: "completed",
    stage: 6,
    article_md: "# Heading in body\n\nThe body text.",
    word_count: 1234,
    cost_usd: 0.42,
    completed_at: "2026-12-10T10:00:00Z",
    pending_interrupt: finishedQuestion,
    ...o,
  } as Partial<Article>);

beforeEach(() => {
  FakeEventSource.instances = [];
  fetchMock.mockReset();
  localStorage.clear();
  localStorage.setItem("blogAgent.author", "Nick");
  loadResponse = () =>
    new Response(JSON.stringify(detail(completed(), [makeMessage({ id: 1, text: "Done." })])), { status: 200 });
  fetchMock.mockImplementation(async (req: Request) =>
    metaResponse(req) ??
    (req.method === "GET" ? loadResponse() : new Response(JSON.stringify(makeArticle()), { status: 200 })),
  );
  vi.stubGlobal("fetch", fetchMock);
});

function renderView() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 0 } } });
  render(
    <QueryClientProvider client={qc}>
      <ArticleView id="a1" eventSource={(url) => new FakeEventSource(url) as unknown as EventSource} />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

const source = () => FakeEventSource.instances[0];

describe("ArticleView", () => {
  it("renders title, meta, body and the Download link", async () => {
    renderView();
    expect(await screen.findByRole("heading", { level: 1, name: "Streaming in 2027" })).toBeInTheDocument();
    expect(screen.getByText("The body text.")).toBeInTheDocument();
    const body = screen.getByRole("article");
    expect(within(body).getByText(/1 234 words/)).toBeInTheDocument();
    expect(within(body).getByText(/Streameye/)).toBeInTheDocument();
    expect(within(body).getByText(/\$0\.42/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download .md" })).toHaveAttribute(
      "href",
      expect.stringMatching(/\/api\/articles\/a1\/export\.md$/),
    );
    expect(screen.getByRole("link", { name: "← All articles" })).toHaveAttribute("href", "/");
    expect(screen.queryByRole("button", { name: "Cancel article" })).not.toBeInTheDocument();
  });

  it("shows the cover: the wide image on wide screens, the 2:1 image below", async () => {
    renderView();
    await screen.findByRole("heading", { level: 1, name: "Streaming in 2027" });
    const body = screen.getByRole("article");
    const source = body.querySelector("picture > source");
    expect(source).toHaveAttribute("media", "(min-width: 1024px)");
    expect(source).toHaveAttribute("srcset", "/article-title-image-1.jpg");
    const img = body.querySelector("picture > img");
    expect(img).toHaveAttribute("src", "/article-title-image-2.jpg");
    expect(img).toHaveAttribute("alt", "");
  });

  it("opens the chat from the Edit article toggle and posts the reply", async () => {
    const user = renderView();
    const toggle = await screen.findByRole("button", { name: "Edit article" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByPlaceholderText("Tell me what to change…")).not.toBeInTheDocument();
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    await user.type(screen.getByPlaceholderText("Tell me what to change…"), "Shorter intro");
    await user.click(screen.getByRole("button", { name: /send/i }));
    await waitFor(() => {
      const post = fetchMock.mock.calls.map((c) => c[0] as Request).find((r) => r.method === "POST");
      expect(post?.url).toMatch(/\/api\/articles\/a1\/reply$/);
    });
    const post = fetchMock.mock.calls.map((c) => c[0] as Request).find((r) => r.method === "POST")!;
    expect(await post.json()).toEqual({ text: "Shorter intro", author: "Nick" });
  });

  it("shows the editing badge and Keep previous version, not Cancel, and opens the chat", async () => {
    renderView();
    await screen.findByRole("heading", { level: 1, name: "Streaming in 2027" });
    await waitFor(() => expect(FakeEventSource.instances.length).toBe(1));
    act(() =>
      source().emit(
        "snapshot",
        detail(completed({ status: "editing", edit_round: 1, pending_interrupt: null, progress_note: "Reviewer pass 1 of up to 2." })),
      ),
    );
    expect(await screen.findByText("Editing · round 1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Keep previous version" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel article" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit article" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("tab", { name: "Edit chat" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Reviewer pass 1 of up to 2.")).toBeInTheDocument();
  });

  it("closes the chat with its close button, back to Details", async () => {
    const user = renderView();
    await user.click(await screen.findByRole("button", { name: "Edit article" }));
    expect(screen.getByRole("tab", { name: "Edit chat" })).toHaveAttribute("aria-selected", "true");
    await user.click(screen.getByRole("button", { name: "Close chat" }));
    expect(screen.getByRole("button", { name: "Edit article" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("tab", { name: "Details" })).toHaveAttribute("aria-selected", "true");
  });

  it("shows the Details tab by default for a completed article", async () => {
    renderView();
    const details = await screen.findByRole("tab", { name: "Details" });
    expect(screen.getByRole("tablist", { name: "Article panel" })).toBeInTheDocument();
    expect(details).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Edit chat" })).toHaveAttribute("aria-selected", "false");
    const panel = screen.getByRole("tabpanel", { name: "Details" });
    expect(details).toHaveAttribute("aria-controls", panel.id);
    // The inactive tab's panel is not rendered, so that tab points at nothing.
    expect(screen.getByRole("tab", { name: "Edit chat" })).not.toHaveAttribute("aria-controls");
    expect(within(panel).getByRole("heading", { name: "Spend by step" })).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Tell me what to change…")).not.toBeInTheDocument();
  });

  it("switches tabs by click and with the arrow keys", async () => {
    const user = renderView();
    await user.click(await screen.findByRole("tab", { name: "Edit chat" }));
    expect(screen.getByRole("tabpanel", { name: "Edit chat" })).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Tell me what to change…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit article" })).toHaveAttribute("aria-pressed", "true");
    screen.getByRole("tab", { name: "Edit chat" }).focus();
    await user.keyboard("{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "Details" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Details" })).toHaveFocus();
  });

  it("opens the chat again when a later question arrives after the user closed it", async () => {
    const user = renderView();
    await screen.findByRole("heading", { level: 1, name: "Streaming in 2027" });
    await waitFor(() => expect(FakeEventSource.instances.length).toBe(1));
    act(() => source().emit("snapshot", detail(completed({ status: "editing", edit_round: 1, pending_interrupt: null }))));
    expect(await screen.findByRole("tab", { name: "Edit chat" })).toHaveAttribute("aria-selected", "true");
    await user.click(screen.getByRole("button", { name: "Close chat" }));
    expect(screen.getByRole("tab", { name: "Details" })).toHaveAttribute("aria-selected", "true");
    act(() =>
      source().emit(
        "article",
        completed({
          status: "needs_input",
          edit_round: 1,
          pending_interrupt: {
            kind: "empty_output",
            stage: 4,
            message: "The model returned nothing.",
            options: [{ id: "retry", label: "Retry" }],
            details: {},
          },
        } as Partial<Article>),
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole("tab", { name: "Edit chat" })).toHaveAttribute("aria-selected", "true"),
    );
  });

  it("shows the approved plan and the last validator feedback below the article, closed", async () => {
    loadResponse = () =>
      new Response(
        JSON.stringify(detail(completed({ plan_md: "## The plan", kept_feedback_md: "- add a link" }))),
        { status: 200 },
      );
    renderView();
    const plan = await screen.findByText("Approved plan");
    expect((plan.closest("details") as HTMLDetailsElement).open).toBe(false);
    expect(screen.getByText("Last validator feedback (applied)")).toBeInTheDocument();
  });

  it("drops a leading H1 that repeats the title", async () => {
    loadResponse = () =>
      new Response(JSON.stringify(detail(completed({ article_md: "#  streaming IN 2027 \n\nThe body text." }))), {
        status: 200,
      });
    renderView();
    expect(await screen.findByText("The body text.")).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("keeps a leading H1 that differs from the title", async () => {
    renderView();
    expect(await screen.findByRole("heading", { level: 1, name: "Heading in body" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Streaming in 2027" })).toBeInTheDocument();
  });

  it("says an unfinished article isn't finished and links to its screen", async () => {
    loadResponse = () => new Response(JSON.stringify(detail(makeArticle({ status: "writing" }))), { status: 200 });
    renderView();
    expect(await screen.findByText("This article isn't finished yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open the article/i })).toHaveAttribute("href", "/articles/a1");
    expect(screen.queryByRole("link", { name: "Download .md" })).not.toBeInTheDocument();
  });

  it("shows the deleted notice on a 404", async () => {
    loadResponse = () => new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    renderView();
    expect(await screen.findByText("This article was deleted.")).toBeInTheDocument();
  });
});

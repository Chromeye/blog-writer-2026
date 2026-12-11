import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Article, ArticleDetail, ChatMessage } from "@/api/types";
import { FakeEventSource } from "@/test/FakeEventSource";
import { metaResponse } from "@/test/meta";
import { makeArticle, makeMessage } from "@/test/factories";
import { ArticleScreen } from "./ArticleScreen";

const fetchMock = vi.fn();
let loadResponse: () => Response;

beforeEach(() => {
  FakeEventSource.instances = [];
  fetchMock.mockReset();
  localStorage.clear();
  localStorage.setItem("blogAgent.author", "Nick");
  loadResponse = () => new Response(JSON.stringify(detail(makeArticle())), { status: 200 });
  fetchMock.mockImplementation(async (req: Request) =>
    metaResponse(req) ??
    (req.method === "GET" ? loadResponse() : new Response(JSON.stringify(makeArticle()), { status: 200 })),
  );
  vi.stubGlobal("fetch", fetchMock);
});

const detail = (article: Article, messages: ChatMessage[] = []): ArticleDetail => ({
  article,
  messages,
});

const plan = {
  kind: "plan_approval",
  stage: 2,
  message: "The plan is ready.",
  options: [
    { id: "approve", label: "Approve plan", primary: true },
    { id: "cancel", label: "Cancel article" },
  ],
  details: { plan: "# The plan body", draft: 1, sources: 3, word_target: 2000 },
};

function renderScreen() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ArticleScreen
        id="a1"
        eventSource={(url) => new FakeEventSource(url) as unknown as EventSource}
      />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

const source = () => FakeEventSource.instances[0];

async function snapshot(article: Article, messages: ChatMessage[] = []) {
  await waitFor(() => expect(FakeEventSource.instances.length).toBe(1));
  act(() => source().emit("snapshot", detail(article, messages)));
}

const needsInput = () =>
  makeArticle({
    status: "needs_input",
    stage: 2,
    plan_md: "# The plan body",
    pending_interrupt: plan,
  } as Partial<Article>);

describe("ArticleScreen", () => {
  it("shows a skeleton while loading", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    renderScreen();
    expect(screen.getByRole("status", { name: "Loading article" })).toBeInTheDocument();
  });

  it("renders the plan and the Approve plan button from a snapshot", async () => {
    renderScreen();
    await snapshot(needsInput(), [makeMessage({ id: 1, text: "The plan is ready.", options: plan.options })]);
    expect(await screen.findByText("The plan body")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeEnabled();
  });

  it("an article event moving to writing disables the reply box", async () => {
    renderScreen();
    await snapshot(needsInput(), [makeMessage({ id: 1, text: "The plan is ready.", options: plan.options })]);
    const box = await screen.findByRole("textbox");
    expect(box).toBeEnabled();
    act(() =>
      source().emit("article", makeArticle({ status: "writing", stage: 3, pending_interrupt: null })),
    );
    await waitFor(() => expect(screen.getByRole("textbox")).toBeDisabled());
  });

  it("appends a chat message once even if the same id arrives again", async () => {
    renderScreen();
    await snapshot(makeArticle(), [makeMessage({ id: 1, text: "First" })]);
    await screen.findByText("First");
    const msg = makeMessage({ id: 2, text: "Agent says hi" });
    act(() => {
      source().emit("chat", msg);
      source().emit("chat", msg);
    });
    expect(await screen.findAllByText("Agent says hi")).toHaveLength(1);
  });

  it("shows the agent's note once, in the chat, with a stage spinner and no live box", async () => {
    renderScreen();
    await snapshot(makeArticle({ status: "researching", progress_note: "Searching: codec news" }));
    expect(await screen.findAllByText("Searching: codec news")).toHaveLength(1);
    expect(screen.getByRole("img", { name: "Working" })).toBeInTheDocument();
  });

  it("shows deleted notice on deleted event", async () => {
    renderScreen();
    await snapshot(makeArticle());
    act(() => source().emit("deleted"));
    expect(await screen.findByText("This article was deleted.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← All articles" })).toHaveAttribute("href", "/");
  });

  it("shows the same notice when the load is a 404", async () => {
    loadResponse = () => new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    renderScreen();
    expect(await screen.findByText("This article was deleted.")).toBeInTheDocument();
  });

  it("a failed load shows the error, Retry and a link back", async () => {
    loadResponse = () => new Response(JSON.stringify({ detail: "Database is down" }), { status: 500 });
    const user = renderScreen();
    expect(await screen.findByText("Couldn't load this article.", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText("Database is down")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← All articles" })).toHaveAttribute("href", "/");
    loadResponse = () => new Response(JSON.stringify(detail(makeArticle({ title: "Back again" }))), { status: 200 });
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Back again" })).toBeInTheDocument();
  });

  it("a network failure on load shows the same error", async () => {
    fetchMock.mockImplementation(async () => {
      throw new TypeError("Failed to fetch");
    });
    renderScreen();
    expect(await screen.findByText("Couldn't load this article.", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("does not show Reconnecting before the first snapshot", async () => {
    renderScreen();
    await screen.findByRole("status", { name: "Loading article" }).catch(() => {});
    await waitFor(() => expect(FakeEventSource.instances.length).toBe(1));
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText("Reconnecting…")).not.toBeInTheDocument();
  });

  it("says live updates stopped when the stream closes", async () => {
    renderScreen();
    await snapshot(makeArticle());
    act(() => source().fail(FakeEventSource.CLOSED));
    expect(
      await screen.findByText("Live updates stopped. Reload the page to continue."),
    ).toBeInTheDocument();
  });

  it("recovers from a reconnect with a new snapshot", async () => {
    renderScreen();
    await snapshot(makeArticle({ status: "researching" }), []);
    act(() => {
      source().emit("chat", makeMessage({ id: 1, text: "Msg one" }));
      source().emit("chat", makeMessage({ id: 2, text: "Msg two" }));
    });
    await screen.findByText("Msg two");
    act(() => source().fail(FakeEventSource.CONNECTING));
    expect(await screen.findByText("Reconnecting…")).toBeInTheDocument();
    act(() =>
      source().emit(
        "snapshot",
        detail(makeArticle({ status: "failed", failed_stage: 1, error: "boom" }), [
          makeMessage({ id: 1, text: "Msg one" }),
          makeMessage({ id: 2, text: "Msg two" }),
          makeMessage({ id: 3, text: "Msg three" }),
        ]),
      ),
    );
    expect(await screen.findByText("Msg three")).toBeInTheDocument();
    expect(screen.getAllByText("Msg one")).toHaveLength(1);
    expect(screen.getAllByText("Msg two")).toHaveLength(1);
    expect(screen.getAllByText(/^Failed at/).length).toBeGreaterThan(0);
    expect(screen.queryByText("Researching")).not.toBeInTheDocument();
    expect(screen.queryByText("Reconnecting…")).not.toBeInTheDocument();
  });

  it("falls back to Article for an empty title and restores the title on unmount", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = render(
      <QueryClientProvider client={qc}>
        <ArticleScreen id="a1" eventSource={(u) => new FakeEventSource(u) as unknown as EventSource} />
      </QueryClientProvider>,
    );
    await snapshot(makeArticle({ title: "" }));
    await waitFor(() => expect(document.title).toBe("Article"));
    view.unmount();
    expect(document.title).toBe("Chromeye X · Blog Agent");
  });

  it("shows Reconnecting while the stream reconnects", async () => {
    renderScreen();
    await snapshot(makeArticle());
    expect(screen.queryByText("Reconnecting…")).not.toBeInTheDocument();
    act(() => source().fail(FakeEventSource.CONNECTING));
    expect(await screen.findByText("Reconnecting…")).toBeInTheDocument();
  });

  it("sets the document title to the article title", async () => {
    renderScreen();
    await snapshot(makeArticle({ title: "Codec wars" }));
    await waitFor(() => expect(document.title).toBe("Codec wars"));
  });

  it("disables Delete and Cancel article while a reply is in flight", async () => {
    let finish!: () => void;
    fetchMock.mockImplementation(async (req: Request) => {
      const meta = metaResponse(req);
      if (meta) return meta;
      if (req.method === "GET") return loadResponse();
      await new Promise<void>((r) => (finish = r));
      return new Response(JSON.stringify(needsInput()), { status: 200 });
    });
    const user = renderScreen();
    await snapshot(needsInput(), [makeMessage({ id: 1, text: "The plan is ready.", options: plan.options })]);
    const approve = await screen.findByRole("button", { name: "Approve plan" });
    expect(screen.getByRole("button", { name: "Delete" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Cancel article" })).toBeEnabled();
    await user.click(approve);
    await waitFor(() => expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled());
    expect(screen.getByRole("button", { name: "Cancel article" })).toBeDisabled();
    await act(async () => finish());
  });

  it("an editing article with completed_at offers Keep previous version and no Cancel article", async () => {
    renderScreen();
    await snapshot(
      makeArticle({
        status: "editing",
        stage: 4,
        article_md: "# Done",
        completed_at: "2026-12-10T10:00:00Z",
      }),
    );
    expect(await screen.findByRole("button", { name: "Keep previous version" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: /Cancel article/ })).not.toBeInTheDocument();
  });
});

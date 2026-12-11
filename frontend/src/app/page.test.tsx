import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeArticle, makeSummary } from "@/test/factories";
import HomePage from "./page";

const fetchMock = vi.fn();

function respond(items = [makeSummary({ id: "a", title: "First" })], counters = { total: 3, in_progress: 2 }) {
  fetchMock.mockImplementation(
    async () => new Response(JSON.stringify({ counters, items }), { status: 200 }),
  );
}

function urls(): URL[] {
  return fetchMock.mock.calls.map((c) => new URL((c[0] as Request).url));
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <HomePage />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

describe("Home page", () => {
  it("shows the header banner image as decoration", () => {
    respond();
    renderPage();
    const img = document.querySelector("img");
    expect(img).not.toBeNull();
    expect(img!.getAttribute("alt")).toBe("");
    expect(img!.getAttribute("src")).toContain("home-title-image.jpg");
  });

  it("renders the counters and rows from the response", async () => {
    respond();
    renderPage();
    expect(await screen.findByText("3")).toBeInTheDocument();
    expect(screen.getByText("total")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("in progress")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "First" })).toBeInTheDocument();
  });

  it("sends the filter as q after a debounce", async () => {
    respond();
    const user = renderPage();
    await screen.findByText("First");
    await user.type(screen.getByLabelText("Filter"), "codec");
    await waitFor(() => expect(urls().some((u) => u.searchParams.get("q") === "codec")).toBe(true));
    // typing did not fire a request per keystroke
    expect(urls().filter((u) => u.searchParams.get("q") !== null).length).toBe(1);
  });

  it("sends the chosen sort", async () => {
    respond();
    const user = renderPage();
    await screen.findByText("First");
    await user.selectOptions(screen.getByLabelText("Sort"), "Title A–Z");
    await waitFor(() => expect(urls().some((u) => u.searchParams.get("sort") === "title_asc")).toBe(true));
  });

  it("shows the empty text", async () => {
    respond([], { total: 0, in_progress: 0 });
    renderPage();
    expect(await screen.findByText("No articles yet. Start one with Start Article.")).toBeInTheDocument();
  });

  it("shows a loading text on the first load, not the empty text", async () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading articles…")).toBeInTheDocument();
    expect(screen.queryByText("No articles yet. Start one with Start Article.")).not.toBeInTheDocument();
  });

  it("keeps the list and counters while a new filter loads", async () => {
    respond();
    const user = renderPage();
    await screen.findByText("First");
    fetchMock.mockImplementation(() => new Promise(() => {}));
    await user.type(screen.getByLabelText("Filter"), "x");
    await waitFor(() => expect(urls().some((u) => u.searchParams.get("q") === "x")).toBe(true));
    expect(screen.getByRole("link", { name: "First" })).toBeInTheDocument();
    expect(screen.getByText("total")).toBeInTheDocument();
    expect(screen.queryByText("Loading articles…")).not.toBeInTheDocument();
  });
});

describe("Home row actions and the list", () => {
  const failed = makeSummary({ id: "f1", title: "Broken", status: "failed" });
  let listCalls: number;
  let retryResponse: () => Promise<Response>;
  let listResponse: () => Promise<Response>;

  beforeEach(() => {
    listCalls = 0;
    retryResponse = async () => new Response(JSON.stringify(makeArticle({ id: "f1", status: "researching" })), { status: 200 });
    listResponse = async () =>
      new Response(JSON.stringify({ counters: { total: 1, in_progress: 0 }, items: [failed] }), { status: 200 });
    fetchMock.mockImplementation((req: Request) => {
      if (req.method === "POST") return retryResponse();
      listCalls += 1;
      return listResponse();
    });
  });

  it("keeps the row locked after Retry resolves until the list has refetched", async () => {
    const user = renderPage();
    const retry = await screen.findByRole("button", { name: "Retry from last checkpoint" });
    listResponse = () => new Promise(() => {}); // the refetch never returns
    await user.click(retry);
    await waitFor(() => expect(listCalls).toBe(2));
    expect(screen.getByRole("button", { name: "Retry from last checkpoint" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
  });

  it("refreshes the list after a 409", async () => {
    retryResponse = async () => new Response(JSON.stringify({ detail: "Article is busy" }), { status: 409 });
    const user = renderPage();
    await user.click(await screen.findByRole("button", { name: "Retry from last checkpoint" }));
    expect(await screen.findByText("Article is busy")).toBeInTheDocument();
    await waitFor(() => expect(listCalls).toBe(2));
  });

  it("clears the row error when a later action starts", async () => {
    retryResponse = async () => new Response(JSON.stringify({ detail: "Article is busy" }), { status: 409 });
    const user = renderPage();
    await user.click(await screen.findByRole("button", { name: "Retry from last checkpoint" }));
    expect(await screen.findByText("Article is busy")).toBeInTheDocument();
    retryResponse = async () => new Response(JSON.stringify(makeArticle({ id: "f1" })), { status: 200 });
    await user.click(await screen.findByRole("button", { name: "Retry from last checkpoint" }));
    await waitFor(() => expect(screen.queryByText("Article is busy")).not.toBeInTheDocument());
  });
});

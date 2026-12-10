import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeSummary } from "@/test/factories";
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
});

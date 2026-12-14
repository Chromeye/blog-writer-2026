import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { budgetOf } from "@/test/budget";
import { makeArticle } from "@/test/factories";
import { testModels } from "@/test/meta";
import { ArticleActions } from "./ArticleActions";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (req: Request) => {
    const path = new URL(req.url).pathname;
    if (path === "/api/budget") return Response.json(budgetOf("reached", 50, 50));
    if (path === "/api/models") return Response.json(testModels);
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
});

function renderActions(thinking: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ArticleActions
        article={makeArticle({ status: "failed", thinking_model: thinking })}
        inFlight={false}
        run={(p) => p}
        onError={() => {}}
      />
    </QueryClientProvider>,
  );
}

describe("ArticleActions at the monthly cap", () => {
  it("disables Retry for a failed paid article but keeps Cancel and Delete", async () => {
    renderActions("thinking");
    const retry = screen.getByRole("button", { name: /Retry/ });
    await vi.waitFor(() => expect(retry).toBeDisabled());
    expect(screen.getByRole("button", { name: /Delete/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Cancel/ })).toBeEnabled();
  });

  it("keeps Retry for a local-model article", async () => {
    renderActions("fast");
    await vi.waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2));
    expect(screen.getByRole("button", { name: /Retry/ })).toBeEnabled();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useArticleStream } from "@/hooks/useArticleStream";
import type { ArticleDetail } from "@/api/types";
import { FakeEventSource } from "@/test/FakeEventSource";
import { makeArticle, makeMessage } from "@/test/factories";

function setup(initialId = "a1") {
  FakeEventSource.instances = [];
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  const hook = renderHook(
    ({ id }: { id: string }) =>
      useArticleStream(id, {
        eventSource: (url) => new FakeEventSource(url) as unknown as EventSource,
      }),
    { wrapper, initialProps: { id: initialId } },
  );
  return { qc, hook, es: FakeEventSource.instances[0] };
}

const detail: ArticleDetail = {
  article: makeArticle(),
  messages: [makeMessage({ id: 1 })],
};

beforeEach(() => vi.restoreAllMocks());

describe("useArticleStream", () => {
  it("opens the events URL", () => {
    const { es } = setup();
    expect(es.url).toBe("http://api.test/api/articles/a1/events");
  });

  it("writes the snapshot into the article query cache", () => {
    const { qc, es } = setup();
    act(() => es.emit("snapshot", detail));
    expect(qc.getQueryData(["article", "a1"])).toEqual(detail);
    act(() => es.emit("chat", makeMessage({ id: 2 })));
    expect(qc.getQueryData<ArticleDetail>(["article", "a1"])?.messages.map((m) => m.id)).toEqual([1, 2]);
  });

  it("collects progress lines", () => {
    const { hook, es } = setup();
    act(() => es.emit("progress", { text: "Searching" }));
    expect(hook.result.current.progress).toEqual(["Searching"]);
  });

  it("closes on deleted", () => {
    const { hook, es } = setup();
    act(() => es.emit("deleted"));
    expect(hook.result.current.deleted).toBe(true);
    expect(es.closed).toBe(true);
    expect(hook.result.current.connection).toBe("closed");
  });

  it("closes on unmount", () => {
    const { hook, es } = setup();
    hook.unmount();
    expect(es.closed).toBe(true);
  });

  it("reports connecting after a recoverable error, open again on a snapshot", () => {
    const { hook, es } = setup();
    expect(hook.result.current.connection).toBe("connecting");
    act(() => es.emit("snapshot", detail));
    expect(hook.result.current.connection).toBe("open");
    act(() => es.fail(FakeEventSource.CONNECTING));
    expect(hook.result.current.connection).toBe("connecting");
  });

  it("refetches the article once when the source closes for good", () => {
    const { qc, hook, es } = setup();
    const spy = vi.spyOn(qc, "invalidateQueries");
    act(() => es.fail(FakeEventSource.CLOSED));
    expect(hook.result.current.connection).toBe("closed");
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith({ queryKey: ["article", "a1"] });
  });

  it("starts clean when the id changes and never writes A's data under B", () => {
    const { qc, hook, es } = setup();
    act(() => es.emit("snapshot", detail));
    act(() => es.emit("progress", { text: "x" }));
    act(() => es.emit("deleted"));
    hook.rerender({ id: "b2" });
    expect(es.closed).toBe(true);
    const next = FakeEventSource.instances[1];
    expect(next.url).toBe("http://api.test/api/articles/b2/events");
    expect(hook.result.current).toEqual({ progress: [], deleted: false, connection: "connecting" });
    expect(qc.getQueryData(["article", "b2"])).toBeUndefined();
    const b = { article: makeArticle({ id: "b2" }), messages: [] };
    act(() => next.emit("snapshot", b));
    expect(qc.getQueryData(["article", "b2"])).toEqual(b);
    expect(hook.result.current.connection).toBe("open");
  });

  it("refetches instead of failing on a malformed event body", () => {
    const { qc, hook, es } = setup();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const bad = es as unknown as { listeners: Map<string, ((e: MessageEvent) => void)[]> };
    act(() => bad.listeners.get("snapshot")![0]({ data: "{not json" } as MessageEvent));
    expect(spy).toHaveBeenCalledWith({ queryKey: ["article", "a1"] });
    expect(hook.result.current.connection).toBe("connecting");
  });

  it("a chat event keeps a newer article a mutation wrote", () => {
    const { qc, es } = setup();
    act(() => es.emit("snapshot", detail));
    const newer = makeArticle({ status: "queued", updated_at: "2026-12-10T09:05:00Z" });
    qc.setQueryData<ArticleDetail>(["article", "a1"], (old) => ({ ...old!, article: newer }));
    act(() => es.emit("chat", makeMessage({ id: 2 })));
    const cached = qc.getQueryData<ArticleDetail>(["article", "a1"])!;
    expect(cached.article).toEqual(newer);
    expect(cached.messages.map((m) => m.id)).toEqual([1, 2]);
  });

  it("an article event older than the cached article is ignored; a newer one applies", () => {
    const { qc, es } = setup();
    const newer = makeArticle({ status: "failed", updated_at: "2026-12-10T09:05:00Z" });
    act(() => es.emit("snapshot", { ...detail, article: newer }));
    act(() => es.emit("article", makeArticle({ status: "queued", updated_at: "2026-12-10T09:04:00Z" })));
    expect(qc.getQueryData<ArticleDetail>(["article", "a1"])?.article.status).toBe("failed");
    act(() => es.emit("article", makeArticle({ status: "researching", updated_at: "2026-12-10T09:06:00Z" })));
    expect(qc.getQueryData<ArticleDetail>(["article", "a1"])?.article.status).toBe("researching");
  });
});

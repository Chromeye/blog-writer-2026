import { describe, expect, it } from "vitest";
import { applyEvent, type LiveState } from "@/lib/stream";
import { makeArticle, makeMessage } from "@/test/factories";

const empty: LiveState = { detail: null, progress: [], deleted: false };
const withMsgs = (...ids: number[]): LiveState => ({
  ...empty,
  detail: { article: makeArticle(), messages: ids.map((id) => makeMessage({ id })) },
});
const ids = (s: LiveState) => s.detail?.messages.map((m) => m.id);

describe("applyEvent", () => {
  it("chat with an existing id leaves messages unchanged", () => {
    const s = withMsgs(1, 2);
    const next = applyEvent(s, { type: "chat", data: makeMessage({ id: 2, text: "dup" }) });
    expect(ids(next)).toEqual([1, 2]);
    expect(next.detail?.messages[1].text).toBe("Hello");
  });

  it("keeps chat ordered by id when they arrive out of order", () => {
    let s = withMsgs(1);
    s = applyEvent(s, { type: "chat", data: makeMessage({ id: 4 }) });
    s = applyEvent(s, { type: "chat", data: makeMessage({ id: 3 }) });
    expect(ids(s)).toEqual([1, 3, 4]);
  });

  it("snapshot after reconnect replaces state and dedupes chat", () => {
    let s = withMsgs(1, 2);
    s = applyEvent(s, { type: "chat", data: makeMessage({ id: 3 }) });
    const article = makeArticle({ title: "Fresh" });
    s = applyEvent(s, {
      type: "snapshot",
      data: { article, messages: [4, 1, 3, 2, 3].map((id) => makeMessage({ id })) },
    });
    expect(ids(s)).toEqual([1, 2, 3, 4]);
    expect(s.detail?.article.title).toBe("Fresh");
  });

  it("snapshot keeps progress", () => {
    let s = applyEvent(empty, { type: "progress", data: { text: "a" } });
    s = applyEvent(s, { type: "snapshot", data: { article: makeArticle(), messages: [] } });
    expect(s.progress).toEqual(["a"]);
  });

  it("article replaces the article, ignored without detail", () => {
    expect(applyEvent(empty, { type: "article", data: makeArticle() })).toBe(empty);
    const s = applyEvent(withMsgs(1), { type: "article", data: makeArticle({ title: "New" }) });
    expect(s.detail?.article.title).toBe("New");
    expect(ids(s)).toEqual([1]);
  });

  it("caps progress at the last 50", () => {
    let s = empty;
    for (let i = 0; i < 60; i++) s = applyEvent(s, { type: "progress", data: { text: `p${i}` } });
    expect(s.progress).toHaveLength(50);
    expect(s.progress[0]).toBe("p10");
    expect(s.progress[49]).toBe("p59");
  });

  it("deleted sets the flag", () => {
    expect(applyEvent(empty, { type: "deleted" }).deleted).toBe(true);
  });
});

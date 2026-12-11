import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import type { ArticleDetail } from "@/api/types";
import { makeArticle, makeMessage } from "@/test/factories";
import { writeArticle } from "./queries";

const key = ["article", "a1"];

describe("writeArticle", () => {
  it("does not put back an older article the stream already moved past", async () => {
    const qc = new QueryClient();
    // SSE delivered queued -> failed before the 202 response arrived.
    const failed = makeArticle({ status: "failed", updated_at: "2026-12-10T09:00:02Z" });
    qc.setQueryData<ArticleDetail>(key, { article: failed, messages: [makeMessage()] });
    await writeArticle(qc, makeArticle({ status: "queued", updated_at: "2026-12-10T09:00:01Z" }));
    expect(qc.getQueryData<ArticleDetail>(key)?.article.status).toBe("failed");
  });

  it("writes a newer (or equally new) article and keeps the messages", async () => {
    const qc = new QueryClient();
    const old = makeArticle({ status: "needs_input", updated_at: "2026-12-10T09:00:01Z" });
    qc.setQueryData<ArticleDetail>(key, { article: old, messages: [makeMessage({ id: 7 })] });
    await writeArticle(qc, makeArticle({ status: "queued", updated_at: "2026-12-10T09:00:02Z" }));
    let cached = qc.getQueryData<ArticleDetail>(key)!;
    expect(cached.article.status).toBe("queued");
    expect(cached.messages.map((m) => m.id)).toEqual([7]);
    await writeArticle(qc, makeArticle({ status: "researching", updated_at: "2026-12-10T09:00:02Z" }));
    cached = qc.getQueryData<ArticleDetail>(key)!;
    expect(cached.article.status).toBe("researching");
  });

  it("compares as times, not strings", async () => {
    const qc = new QueryClient();
    const cur = makeArticle({ status: "failed", updated_at: "2026-12-10T10:00:00+01:00" });
    qc.setQueryData<ArticleDetail>(key, { article: cur, messages: [] });
    // 09:30Z is later than 10:00+01:00 (09:00Z) although it sorts lower as a string.
    await writeArticle(qc, makeArticle({ status: "queued", updated_at: "2026-12-10T09:30:00Z" }));
    expect(qc.getQueryData<ArticleDetail>(key)?.article.status).toBe("queued");
  });

  it("creates no detail entry with an empty chat when none is cached", async () => {
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries");
    await writeArticle(qc, makeArticle({ status: "queued" }));
    expect(qc.getQueryData(key)).toBeUndefined();
    expect(spy).toHaveBeenCalledWith({ queryKey: key });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["articles"] });
  });
});

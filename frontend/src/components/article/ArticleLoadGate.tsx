"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { ApiError } from "@/api/client";
import { useArticle } from "@/api/queries";
import type { Article, ChatMessage } from "@/api/types";
import { Button } from "@/components/Button";
import { useArticleInFlight } from "@/hooks/useArticleInFlight";
import { useArticleStream } from "@/hooks/useArticleStream";

const panel = "rounded-xl border border-border bg-surface p-6";

export type GateState = {
  article: Article;
  messages: ChatMessage[];
  progress: ReturnType<typeof useArticleStream>["progress"];
  inFlight: boolean;
  run: <T>(p: Promise<T>) => Promise<T>;
};

function Deleted() {
  return (
    <div className={`${panel} space-y-3 text-center`}>
      <p className="text-[15px] text-ink">This article was deleted.</p>
      <Link
        href="/"
        className="inline-flex min-h-11 items-center text-[15px] font-semibold text-link underline"
      >
        ← All articles
      </Link>
    </div>
  );
}

/** Loads one article, follows its stream, and handles loading, deleted, error and connection states for the article screens. */
export function ArticleLoadGate({
  id,
  eventSource,
  children,
}: {
  id: string;
  eventSource?: (url: string) => EventSource;
  children: (s: GateState) => ReactNode;
}) {
  const query = useArticle(id);
  const { progress, deleted, connection } = useArticleStream(id, { eventSource });
  const { inFlight, run } = useArticleInFlight(id);
  const loaded = query.data !== undefined;
  const title = query.data?.article.title;
  // "Reconnecting…" only makes sense after the stream has been up once.
  const [wasOpen, setWasOpen] = useState(false);
  if (connection === "open" && !wasOpen) setWasOpen(true);

  useEffect(() => {
    if (!loaded) return;
    document.title = title || "Article";
    return () => {
      document.title = "Chromeye X · Blog Agent";
    };
  }, [loaded, title]);

  if (deleted || (query.error instanceof ApiError && query.error.status === 404)) {
    return <Deleted />;
  }
  if (!query.data && query.isError) {
    const messages = query.error instanceof ApiError ? query.error.messages : [query.error.message];
    return (
      <div role="alert" className={`${panel} space-y-3`}>
        <p className="text-[15px] font-semibold text-ink">Couldn&apos;t load this article.</p>
        {messages.map((m) => (
          <p key={m} className="text-[14px] text-muted">
            {m}
          </p>
        ))}
        <div className="flex items-center gap-4">
          <Button variant="primary" onClick={() => void query.refetch()}>Retry</Button>
          <Link
            href="/"
            className="inline-flex min-h-11 items-center text-[15px] font-semibold text-link underline"
          >
            ← All articles
          </Link>
        </div>
      </div>
    );
  }
  if (!query.data) {
    return (
      <div
        role="status"
        aria-label="Loading article"
        className={`${panel} min-h-64 animate-pulse bg-subtle`}
      />
    );
  }

  return (
    <>
      {connection === "connecting" && wasOpen && (
        <p className="mb-3 text-[13px] text-muted">Reconnecting…</p>
      )}
      {connection === "closed" && (
        <p className="mb-3 text-[13px] text-muted">Live updates stopped. Reload the page to continue.</p>
      )}
      {children({ ...query.data, progress, inFlight, run })}
    </>
  );
}

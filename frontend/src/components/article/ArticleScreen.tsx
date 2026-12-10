"use client";

import Link from "next/link";
import { useEffect } from "react";
import { ApiError } from "@/api/client";
import { useArticle } from "@/api/queries";
import { ChatPanel } from "@/components/chat/ChatPanel";
import { useArticleInFlight } from "@/hooks/useArticleInFlight";
import { useArticleStream } from "@/hooks/useArticleStream";
import { ArticleForm } from "./ArticleForm";
import { LiveProgress } from "./LiveProgress";
import { ProgressBody } from "./ProgressBody";
import { ProgressHeader } from "./ProgressHeader";

const panel = "rounded-xl border border-border bg-surface p-6";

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

export function ArticleScreen({
  id,
  eventSource,
}: {
  id: string;
  eventSource?: (url: string) => EventSource;
}) {
  const query = useArticle(id);
  const { progress, deleted, connection } = useArticleStream(id, { eventSource });
  const { inFlight, run } = useArticleInFlight(id);
  const title = query.data?.article.title;

  useEffect(() => {
    if (title) document.title = title;
  }, [title]);

  if (deleted || (query.error instanceof ApiError && query.error.status === 404)) {
    return <Deleted />;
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

  const { article, messages } = query.data;
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
      <section aria-label="Progress" className={`${panel} space-y-6`}>
        {connection === "connecting" && <p className="text-[13px] text-muted">Reconnecting…</p>}
        <ProgressHeader article={article} inFlight={inFlight} run={run} />
        <LiveProgress article={article} progress={progress} />
        <ProgressBody article={article} messages={messages} />
      </section>
      <aside aria-label="Article" className="flex flex-col gap-6">
        <ArticleForm mode="readonly" article={article} />
        <ChatPanel article={article} messages={messages} inFlight={inFlight} run={run} />
      </aside>
    </div>
  );
}

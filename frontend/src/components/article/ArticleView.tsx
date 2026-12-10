"use client";

import Link from "next/link";
import { useState } from "react";
import { apiUrl } from "@/api/client";
import type { Article } from "@/api/types";
import { ArticleActions } from "@/components/ArticleActions";
import { Badge } from "@/components/Badge";
import { ChatPanel } from "@/components/chat/ChatPanel";
import { Markdown } from "@/components/Markdown";
import { companyLabel, formatCost, formatDate, formatInt } from "@/lib/format";
import { actions, badge, LABEL } from "@/lib/status";
import { ArticleLoadGate, type GateState } from "./ArticleLoadGate";

const barLink =
  "inline-flex min-h-11 items-center justify-center rounded-control border border-border-input bg-surface px-4 text-[15px] font-semibold text-ink hover:bg-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-link";

function Body({ article, messages, inFlight, run }: GateState) {
  // null = follow the status: the chat opens by itself while an edit pass runs or a question is pending.
  const [chosen, setChosen] = useState<boolean | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const open = chosen ?? (article.status === "editing" || article.status === "needs_input");
  const b = badge(article);
  const a = actions(article, inFlight);
  const unfinished = article.article_md === "";

  const meta = [
    formatDate(article.completed_at ?? article.created_at),
    article.author,
    `${formatInt(article.word_count)} words`,
    companyLabel(article.company),
    `Spend ${formatCost(article.cost_usd)}`,
  ].join(" · ");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Link href="/" className="mr-auto inline-flex min-h-11 items-center text-[15px] font-semibold text-link underline">
          ← All articles
        </Link>
        {a.download && (
          <a href={apiUrl(`/api/articles/${article.id}/export.md`)} download className={barLink}>
            {LABEL.download}
          </a>
        )}
        {!unfinished && (
          <button
            type="button"
            aria-pressed={open}
            onClick={() => setChosen(!open)}
            className={`${barLink} aria-pressed:border-ink aria-pressed:bg-subtle`}
          >
            {LABEL.edit}
          </button>
        )}
        <ArticleActions article={article} inFlight={inFlight} run={run} onError={setErrors} />
      </div>
      {errors.length > 0 && (
        <div role="alert" className="text-[14px] text-action-tint-text">
          {errors.map((m) => (
            <p key={m}>{m}</p>
          ))}
        </div>
      )}
      <div className={`grid items-start gap-6 ${open ? "lg:grid-cols-[minmax(0,1fr)_380px]" : ""}`}>
        <article className="min-w-0 rounded-xl border border-border bg-surface p-6 sm:p-8">
          {unfinished ? (
            <div className="space-y-3 text-center">
              <p className="text-[15px] text-ink">This article isn&apos;t finished yet.</p>
              <Link
                href={`/articles/${article.id}`}
                className="inline-flex min-h-11 items-center text-[15px] font-semibold text-link underline"
              >
                Open the article in progress
              </Link>
            </div>
          ) : (
            <>
              <div aria-hidden="true" className="mb-6 h-[220px] w-full rounded-xl bg-subtle" />
              <Badge tone={b.tone}>{b.text}</Badge>
              <h1 className="mt-3 font-heading text-3xl font-bold tracking-tight">{article.title}</h1>
              <p className="mt-2 mb-6 text-[14px] text-muted">{meta}</p>
              <Markdown>{article.article_md}</Markdown>
            </>
          )}
        </article>
        {open && !unfinished && (
          <div aria-label="Edit chat" className="flex min-h-0 flex-col lg:sticky lg:top-6 lg:max-h-[calc(100vh-3rem)]">
            <ChatPanel
              article={article as Article}
              messages={messages}
              inFlight={inFlight}
              run={run}
              onClose={() => setChosen(false)}
            />
          </div>
        )}
      </div>
    </div>
  );
}

export function ArticleView({
  id,
  eventSource,
}: {
  id: string;
  eventSource?: (url: string) => EventSource;
}) {
  return (
    <ArticleLoadGate id={id} eventSource={eventSource}>
      {(s) => <Body {...s} />}
    </ArticleLoadGate>
  );
}

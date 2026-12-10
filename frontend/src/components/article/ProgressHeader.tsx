"use client";

import Link from "next/link";
import { useState } from "react";
import { apiUrl } from "@/api/client";
import type { Article } from "@/api/types";
import { ArticleActions } from "@/components/ArticleActions";
import { Badge } from "@/components/Badge";
import { formatCost, formatDate, formatInt } from "@/lib/format";
import { badge } from "@/lib/status";
import { StageBar } from "./StageBar";

type Props = {
  article: Article;
  inFlight: boolean;
  run: <T>(p: Promise<T>) => Promise<T>;
};

const linkButton =
  "inline-flex min-h-11 items-center justify-center rounded-control border border-border-input bg-surface px-4 text-[15px] font-semibold text-ink hover:bg-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-link";

function timestamp(a: Article): string {
  if (a.status === "completed" && a.completed_at) return `Completed ${formatDate(a.completed_at)}`;
  if (a.status === "needs_input") return `Paused ${formatDate(a.updated_at)}`;
  return `Started ${formatDate(a.created_at)}`;
}

export function ProgressHeader({ article, inFlight, run }: Props) {
  const [errors, setErrors] = useState<string[]>([]);
  const b = badge(article);
  const completed = article.status === "completed" && article.article_md !== "";
  return (
    <header className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-heading text-2xl font-bold tracking-tight">{article.title}</h1>
          <p className="mt-1 text-[14px] text-muted">{timestamp(article)}</p>
        </div>
        <Badge tone={b.tone}>{b.text}</Badge>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <ArticleActions article={article} inFlight={inFlight} run={run} onError={setErrors} />
        {completed && (
          <>
            <a href={apiUrl(`/api/articles/${article.id}/export.md`)} download className={linkButton}>
              Download .md
            </a>
            <Link href={`/articles/${article.id}/view`} className={linkButton}>
              Open in Article View
            </Link>
          </>
        )}
      </div>
      {errors.length > 0 && (
        <div role="alert" className="text-[14px] text-action-tint-text">
          {errors.map((m) => (
            <p key={m}>{m}</p>
          ))}
        </div>
      )}
      <p className="text-[14px] text-muted">
        {`Spend ${formatCost(article.cost_usd)} · ${formatInt(article.input_tokens)} in / ${formatInt(article.output_tokens)} out tokens · ${article.thinking_model} / ${article.fast_model}`}
      </p>
      <StageBar
        current={article.status === "failed" ? (article.failed_stage ?? article.stage) : article.stage}
        round={article.research_round}
        failed={article.status === "failed"}
        complete={article.status === "completed"}
      />
    </header>
  );
}

"use client";

import Link from "next/link";
import { useState } from "react";
import type { ArticleSummary } from "@/api/types";
import { ArticleActions } from "@/components/ArticleActions";
import { Badge } from "@/components/Badge";
import { useArticleInFlight } from "@/hooks/useArticleInFlight";
import { companyLabel, formatCost, formatDate, formatInt } from "@/lib/format";
import { badge } from "@/lib/status";

export function href(a: ArticleSummary): string {
  return a.status === "completed" ? `/articles/${a.id}/view` : `/articles/${a.id}`;
}

export function ArticleRow({ article }: { article: ArticleSummary }) {
  const { inFlight, run } = useArticleInFlight(article.id);
  const [errors, setErrors] = useState<string[]>([]);
  const b = badge(article);
  const meta = [
    formatDate(article.created_at),
    article.author,
    `${formatInt(article.word_count)} words`,
    companyLabel(article.company),
    ...(article.cost_usd > 0 ? [formatCost(article.cost_usd)] : []),
  ].join(" · ");

  return (
    <li className="flex flex-col gap-2 rounded-panel border border-border bg-surface px-5 py-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex min-w-0 flex-[1_1_320px] flex-col gap-1.5">
          <Link href={href(article)} className="text-lg font-semibold text-link hover:underline">
            {article.title}
          </Link>
          <span className="text-sm text-muted">{meta}</span>
        </div>
        <Badge tone={b.tone}>{b.text}</Badge>
        <ArticleActions
          article={article}
          inFlight={inFlight}
          run={(p) => {
            setErrors([]);
            return run(p);
          }}
          onError={setErrors}
        />
      </div>
      {errors.length > 0 && (
        <div role="alert" className="text-sm text-action-tint-text">
          {errors.map((m, i) => (
            <p key={i}>{m}</p>
          ))}
        </div>
      )}
    </li>
  );
}

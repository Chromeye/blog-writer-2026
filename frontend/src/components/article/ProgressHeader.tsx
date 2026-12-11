"use client";

import Link from "next/link";
import { useState } from "react";
import { apiUrl } from "@/api/client";
import { useModels } from "@/api/queries";
import type { Article } from "@/api/types";
import { ArticleActions } from "@/components/ArticleActions";
import { Badge } from "@/components/Badge";
import { Disclosure } from "@/components/Disclosure";
import { formatCost, formatDate, formatInt } from "@/lib/format";
import { domainOf } from "@/lib/sources";
import { actions, badge, isBusy } from "@/lib/status";
import { safeHref } from "@/lib/url";
import { SpendTable } from "./SpendTable";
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

const pill = "rounded-full bg-subtle px-3 py-1";

/** Compact live facts: spend, tokens, sources and the article's models. */
function RunFacts({ article }: { article: Article }) {
  const models = useModels();
  const label = (id: string) => models.data?.find((m) => m.id === id)?.label ?? id;
  const n = article.sources.length;
  return (
    <ul aria-label="Run facts" className="flex flex-wrap gap-2 text-[14px]">
      <li className={pill}>
        <strong>{formatCost(article.cost_usd)}</strong> so far
      </li>
      <li className={pill}>
        <strong>{formatInt(article.input_tokens)}</strong> in · <strong>{formatInt(article.output_tokens)}</strong> out
        tokens
      </li>
      <li className={pill}>
        <strong>{n}</strong> {n === 1 ? "source" : "sources"}
      </li>
      <li className={pill}>{`Thinking: ${label(article.thinking_model)} · Fast: ${label(article.fast_model)}`}</li>
    </ul>
  );
}

const block = "rounded-panel border border-border px-4";
const summary = "min-h-11 font-bold";

/** Blocks under the stage bar: the sources found so far and the spend by step, both open at first. */
export function RunDetails({ article }: { article: Article }) {
  return (
    <div className="space-y-3">
      {article.sources.length > 0 && (
        <Disclosure defaultOpen className={block} summaryClassName={summary} title={`Sources found so far (${article.sources.length})`}>
          <ol className="mb-3 flex flex-col gap-2 text-[14px]">
            {article.sources.map((s, i) => {
              const href = safeHref(s.url);
              return (
                <li key={`${s.url}-${i}`} className="flex justify-between gap-3">
                  {href ? (
                    <a href={href} target="_blank" rel="noreferrer" className="font-semibold text-link hover:text-link-hover">
                      {s.title}
                    </a>
                  ) : (
                    <span className="font-semibold">{s.title}</span>
                  )}
                  <span className="whitespace-nowrap text-muted">{`${domainOf(s.url)} · ${s.score.toFixed(2)}`}</span>
                </li>
              );
            })}
          </ol>
        </Disclosure>
      )}
      <Disclosure defaultOpen className={block} summaryClassName={summary} title="Spend by step">
        <div className="mb-3">
          <SpendTable article={article} />
        </div>
      </Disclosure>
    </div>
  );
}

export function ProgressHeader({ article, inFlight, run }: Props) {
  const [errors, setErrors] = useState<string[]>([]);
  const b = badge(article);
  const canDownload = actions(article, inFlight).download;
  const completed = article.status === "completed" && canDownload;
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
        {canDownload && (
          <a href={apiUrl(`/api/articles/${article.id}/export.md`)} download className={linkButton}>
            Download .md
          </a>
        )}
        {completed && (
          <Link href={`/articles/${article.id}/view`} className={linkButton}>
            Open in Article View
          </Link>
        )}
      </div>
      {errors.length > 0 && (
        <div role="alert" className="text-[14px] text-action-tint-text">
          {errors.map((m) => (
            <p key={m}>{m}</p>
          ))}
        </div>
      )}
      <RunFacts article={article} />
      <StageBar
        current={article.status === "failed" ? (article.failed_stage ?? article.stage) : article.stage}
        round={article.research_round}
        failed={article.status === "failed"}
        complete={article.status === "completed"}
        working={isBusy(article)}
      />
    </header>
  );
}

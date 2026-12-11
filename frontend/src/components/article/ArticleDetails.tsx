"use client";

import { useId, useState, type ReactNode } from "react";
import { useArticleUsage, useModels, usageStamp, useSettings } from "@/api/queries";
import type { Article } from "@/api/types";
import { formatCost, formatDate, formatDuration, formatInt } from "@/lib/format";
import { citedSources, domainOf } from "@/lib/sources";
import { safeHref } from "@/lib/url";
import { modelOf, SpendTable, sum, where } from "./SpendTable";

const h2 = "font-heading text-[18px] font-bold";
const dl = "grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1.5 text-[14px]";
const dt = "font-semibold text-muted";

function LocalTag({ local }: { local: boolean | undefined }) {
  if (local === undefined) return null;
  return (
    <span
      className={`ml-1.5 rounded-full px-2 py-px text-[12px] font-bold ${local ? "bg-subtle text-body2" : "bg-info-tint text-info-text"}`}
    >
      {where(local)}
    </span>
  );
}

function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id={id} className={h2}>
          {title}
        </h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <li className="rounded-panel border border-border p-3">
      <div className="text-[13px] font-semibold text-muted">{label}</div>
      <div className="font-heading text-2xl font-bold">{value}</div>
      <div className="text-[13px] text-muted">{note}</div>
    </li>
  );
}

function Sources({ article }: { article: Article }) {
  const [citedOnly, setCitedOnly] = useState(false);
  const cited = citedSources(article.article_md, article.sources);
  const shown = citedOnly ? article.sources.filter((s) => cited.has(s.url)) : article.sources;
  return (
    <Section
      title="Sources"
      aside={
        <span className="text-[13px] text-muted">{`${article.sources.length} researched · ${cited.size} cited`}</span>
      }
    >
      <label className="flex min-h-11 items-center gap-2 text-[14px] font-semibold">
        <input
          type="checkbox"
          checked={citedOnly}
          onChange={(e) => setCitedOnly(e.target.checked)}
          className="size-[18px] accent-action"
        />
        Cited only
      </label>
      <ol className="flex flex-col gap-2.5">
        {shown.map((s, i) => {
          const n = cited.get(s.url);
          const href = safeHref(s.url);
          return (
            <li key={`${s.url}-${i}`} className="flex items-start gap-2.5 border-t border-border pt-2.5">
              <span
                className={`min-w-8 flex-none rounded-control py-0.5 text-center text-[13px] font-bold ${n ? "bg-action-tint text-action-tint-text" : "bg-subtle text-muted"}`}
              >
                <span aria-hidden="true">{n ? `[${n}]` : "–"}</span>
                <span className="sr-only">{n ? `cited, source ${n}` : "not cited"}</span>
              </span>
              <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                {href ? (
                  <a
                    href={href}
                    target="_blank"
                    rel="noreferrer"
                    className="text-[15px] leading-snug font-semibold text-link hover:text-link-hover"
                  >
                    {s.title}
                  </a>
                ) : (
                  <span className="text-[15px] leading-snug font-semibold">{s.title}</span>
                )}
                <span className="text-[13px] text-muted">{`${domainOf(s.url)} · relevance ${s.score.toFixed(2)}`}</span>
              </div>
            </li>
          );
        })}
      </ol>
    </Section>
  );
}

/** The Details tab of Article View: totals, spend by step, models, run history and sources. */
export function ArticleDetails({ article }: { article: Article }) {
  const usage = useArticleUsage(article.id, usageStamp(article));
  const models = useModels();
  const settings = useSettings();
  const thinking = modelOf(models.data, article.thinking_model);
  const fast = modelOf(models.data, article.fast_model);
  const calls = usage.data ? `${formatInt(sum(usage.data, "calls"))} model calls` : "";
  const target = settings.data ? `words · current target ${formatInt(settings.data.word_target)}` : "words";
  return (
    <div className="flex flex-col gap-6">
      <ul aria-label="Totals" className="grid grid-cols-2 gap-2.5">
        <Tile label="Spend" value={formatCost(article.cost_usd)} note={calls} />
        <Tile
          label="Tokens"
          value={formatInt(article.input_tokens + article.output_tokens)}
          note={`${formatInt(article.input_tokens)} in · ${formatInt(article.output_tokens)} out`}
        />
        <Tile label="Length" value={formatInt(article.word_count)} note={target} />
        <Tile
          label="Time"
          value={article.completed_at ? formatDuration(article.created_at, article.completed_at) : "—"}
          note="start to latest completion"
        />
      </ul>
      <Section title="Spend by step">
        <SpendTable article={article} />
      </Section>
      <Section title="Models">
        <dl className={dl}>
          <dt className={dt}>Thinking</dt>
          <dd>
            {thinking.label}
            <LocalTag local={thinking.local} />
          </dd>
          <dt className={dt}>Fast</dt>
          <dd>
            {fast.label}
            <LocalTag local={fast.local} />
          </dd>
        </dl>
        <p className="text-[13px] text-muted">Fixed when the article started.</p>
      </Section>
      <Section title="Run history">
        <dl className={dl}>
          <dt className={dt}>Started</dt>
          <dd>{formatDate(article.created_at)}</dd>
          <dt className={dt}>Last completed</dt>
          <dd>{article.completed_at ? formatDate(article.completed_at) : "—"}</dd>
          <dt className={dt}>Last change</dt>
          <dd>{formatDate(article.updated_at)}</dd>
          <dt className={dt}>Research</dt>
          <dd>{article.research_round === 1 ? "1 round" : `${article.research_round} rounds`}</dd>
          <dt className={dt}>Edit passes</dt>
          <dd>{article.edit_round}</dd>
        </dl>
      </Section>
      <Sources article={article} />
    </div>
  );
}

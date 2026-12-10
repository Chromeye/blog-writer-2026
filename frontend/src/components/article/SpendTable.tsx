"use client";

import { ApiError } from "@/api/client";
import { useArticleUsage, useModels, usageStamp } from "@/api/queries";
import type { Article, ModelInfo, StepUsage } from "@/api/types";
import { formatCost, formatInt } from "@/lib/format";

const STEP_LABEL: Record<string, string> = {
  query_gen: "Query generation",
  query_select: "Query selection",
  router: "Reply routing",
  analyser: "Analyser (plan)",
  writer: "Writer",
  validator: "Validator",
};

/** The model's label and whether it is local, or its id alone if it is no longer listed. */
export function modelOf(models: ModelInfo[] | undefined, id: string): { label: string; local?: boolean } {
  const m = models?.find((x) => x.id === id);
  return m ? { label: m.label, local: m.local } : { label: id };
}

export function where(local: boolean | undefined): string {
  return local === undefined ? "" : local ? "local" : "cloud";
}

function errorText(e: unknown): string[] {
  return e instanceof ApiError ? e.messages : [e instanceof Error ? e.message : String(e)];
}

export function sum(rows: StepUsage[], key: "calls" | "input_tokens" | "output_tokens" | "cost_usd"): number {
  return rows.reduce((n, r) => n + r[key], 0);
}

/** Spend per step (model role) and model, with a total row. Live: refetches when the article's totals change. */
export function SpendTable({ article }: { article: Article }) {
  const usage = useArticleUsage(article.id, usageStamp(article));
  const models = useModels();
  if (usage.isError && !usage.data) {
    return (
      <div role="alert" className="text-[14px] text-action-tint-text">
        {errorText(usage.error).map((m) => (
          <p key={m}>{m}</p>
        ))}
      </div>
    );
  }
  if (!usage.data) return <p className="text-[14px] text-muted">Loading…</p>;
  const rows = usage.data;
  if (rows.length === 0) return <p className="text-[14px] text-muted">No model calls yet.</p>;
  const cell = "px-2 py-2 text-right";
  return (
    <div className="space-y-2">
      <div className="overflow-x-auto">
        <table aria-label="Spend by step" className="w-full border-collapse text-[14px]">
          <thead>
            <tr className="text-left text-[13px] text-muted">
              <th className="py-1.5 pr-2 font-semibold">Step</th>
              <th className="px-2 py-1.5 text-right font-semibold">Calls</th>
              <th className="px-2 py-1.5 text-right font-semibold">Tokens in / out</th>
              <th className="py-1.5 pl-2 text-right font-semibold">Cost</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const m = modelOf(models.data, r.model_id);
              return (
                <tr key={`${r.role}-${r.model_id}`} className="border-t border-border">
                  <td className="py-2 pr-2">
                    <div className="font-semibold">{STEP_LABEL[r.role] ?? r.role}</div>
                    <div className="text-[13px] text-muted">
                      {m.local === undefined ? m.label : `${m.label} · ${where(m.local)}`}
                    </div>
                  </td>
                  <td className={cell}>{formatInt(r.calls)}</td>
                  <td className={`${cell} whitespace-nowrap`}>
                    {`${formatInt(r.input_tokens)} / ${formatInt(r.output_tokens)}`}
                  </td>
                  <td className="py-2 pl-2 text-right">{formatCost(r.cost_usd)}</td>
                </tr>
              );
            })}
            <tr className="border-t-2 border-ink font-bold">
              <td className="py-2 pr-2">Total</td>
              <td className={cell}>{formatInt(sum(rows, "calls"))}</td>
              <td className={`${cell} whitespace-nowrap`}>
                {`${formatInt(sum(rows, "input_tokens"))} / ${formatInt(sum(rows, "output_tokens"))}`}
              </td>
              <td className="py-2 pl-2 text-right">{formatCost(sum(rows, "cost_usd"))}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="text-[13px] text-muted">Local models cost $0.00. Edit passes are included.</p>
    </div>
  );
}

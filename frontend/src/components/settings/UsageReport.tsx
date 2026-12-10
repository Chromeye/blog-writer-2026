"use client";

import { useState, useSyncExternalStore } from "react";
import { useUsage } from "@/api/queries";
import { ApiError } from "@/api/client";
import { formatCost, formatInt } from "@/lib/format";

function currentMonth(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

const subscribeNever = () => () => {};

/** The current month on the client; "" on the server (the page is prerendered at build time). */
function useCurrentMonth(): string {
  return useSyncExternalStore(subscribeNever, currentMonth, () => "");
}

const th = "px-3 py-2 text-[13px] font-semibold text-muted";

export function UsageReport({ month: initial }: { month?: string }) {
  const now = useCurrentMonth();
  const [picked, setMonth] = useState<string | null>(initial ?? null);
  const month = picked ?? now;
  // Nothing to ask for until the client knows the month.
  const usage = useUsage(month || undefined, month !== "" || picked !== null);
  const data = usage.data;

  return (
    <section className="flex flex-col gap-4 rounded-xl border border-border bg-surface px-7 py-6">
      <h2 className="font-heading text-xl font-bold">Spend</h2>
      <label className="flex w-fit flex-col gap-1.5 text-[13px] font-semibold text-muted">
        Month
        <input
          type="month"
          className="min-h-11 rounded-control border border-border-input bg-surface px-3.5 text-[15px] font-normal text-ink"
          value={month}
          onChange={(e) => setMonth(e.target.value)}
        />
      </label>
      {usage.isError && (
        <p role="alert" className="text-sm text-action-tint-text">
          {usage.error instanceof ApiError ? usage.error.messages.join(" ") : "Something went wrong"}
        </p>
      )}
      {data && data.models.length === 0 && <p className="text-[15px] text-muted">No model calls this month.</p>}
      {data && data.models.length > 0 && (
        <table className="w-full border-collapse text-[15px]">
          <thead>
            <tr className="border-b border-border">
              <th scope="col" className={`${th} text-left`}>
                Model
              </th>
              <th scope="col" className={`${th} text-right`}>
                Calls
              </th>
              <th scope="col" className={`${th} text-right`}>
                Input tokens
              </th>
              <th scope="col" className={`${th} text-right`}>
                Output tokens
              </th>
              <th scope="col" className={`${th} text-right`}>
                Cost
              </th>
            </tr>
          </thead>
          <tbody>
            {data.models.map((m) => (
              <tr key={m.model_id} className="border-b border-border">
                <td className="px-3 py-2">{m.label}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatInt(m.calls)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatInt(m.input_tokens)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatInt(m.output_tokens)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatCost(m.cost_usd)}</td>
              </tr>
            ))}
            <tr className="font-semibold">
              <td className="px-3 py-2" colSpan={4}>
                Total
              </td>
              <td className="px-3 py-2 text-right tabular-nums">{formatCost(data.total_cost_usd)}</td>
            </tr>
          </tbody>
        </table>
      )}
    </section>
  );
}

"use client";

import { useBudget } from "@/api/queries";
import { formatCost } from "@/lib/format";

/** Read-only: the cap is set in the server's .env, never from the UI. */
export function BudgetRow() {
  const b = useBudget().data;
  if (!b) return null;
  return (
    <section className="flex flex-col gap-1 rounded-xl border border-border bg-surface px-7 py-6">
      <h2 className="font-heading text-xl font-bold">Monthly budget</h2>
      {b.cap_usd == null ? (
        <p className="text-[15px] text-body2">No monthly cap set</p>
      ) : (
        <>
          <p className="text-[15px] text-ink">{`${formatCost(b.spent_usd)} of ${formatCost(b.cap_usd)} this month`}</p>
          <p className="text-[13px] text-muted">Set by the administrator (MONTHLY_SPEND_CAP_USD)</p>
        </>
      )}
    </section>
  );
}

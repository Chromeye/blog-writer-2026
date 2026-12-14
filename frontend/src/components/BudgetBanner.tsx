"use client";

import { useBudget } from "@/api/queries";
import { Banner } from "@/components/article/sections/Banner";
import { formatCost } from "@/lib/format";

/** Monthly budget warning (80%) or stop (cap reached), shown above every page. */
export function BudgetBanner() {
  const b = useBudget().data;
  if (!b || b.cap_usd == null || (b.state !== "warning" && b.state !== "reached")) return null;
  return (
    <div className="mb-6">
      {b.state === "warning" ? (
        <Banner tone="warning" role="status">
          {`80% of this month's budget used (${formatCost(b.spent_usd)} of ${formatCost(b.cap_usd)}).`}
        </Banner>
      ) : (
        <Banner tone="alert" role="status">
          Monthly budget reached. Articles using cloud models are paused until next month; local-model articles
          still work.
        </Banner>
      )}
    </div>
  );
}

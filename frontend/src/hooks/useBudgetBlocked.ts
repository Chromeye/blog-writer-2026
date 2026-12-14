"use client";

import { useBudget, useModels } from "@/api/queries";
import { budgetBlocks } from "@/lib/budget";

/** True when the monthly cap is reached and these models include a paid one.
 * With no ids (a list row, or settings still loading) nothing is fetched. */
export function useBudgetBlocked(ids: string[]): boolean {
  const known = ids.length > 0;
  const budget = useBudget(known).data;
  const models = useModels(known).data;
  return budgetBlocks(budget, models, ids);
}

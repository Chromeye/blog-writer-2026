import type { BudgetReport, ModelInfo } from "@/api/types";

/** Under a control a paid article can't use while the monthly cap is reached. */
export const BLOCKED_NOTE = "Monthly budget reached. Articles using only local models still work.";

/** Options the server allows at the cap: they call no model. */
export const FREE_OPTIONS: readonly string[] = ["cancel", "finish"];

/** True if any id is a known non-local model. False while models load: the server still refuses. */
export function isPaid(models: ModelInfo[] | undefined, ids: string[]): boolean {
  if (!models) return false;
  return ids.some((id) => models.some((m) => m.id === id && !m.local));
}

/** True when the monthly cap is reached and these models include a paid one. */
export function budgetBlocks(
  budget: BudgetReport | undefined,
  models: ModelInfo[] | undefined,
  ids: string[],
): boolean {
  return budget?.state === "reached" && isPaid(models, ids);
}

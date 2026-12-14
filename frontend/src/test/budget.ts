import type { BudgetReport } from "@/api/types";

export function budgetOf(state: BudgetReport["state"], spent = 41.3, cap: number | null = 50): BudgetReport {
  return { month: "2026-12", spent_usd: spent, cap_usd: state === "none" ? null : cap, state };
}

/** Verbatim from backend/src/blog_agent/runs/stages.py STAGES. */
export const STAGES: readonly string[] = [
  "Researching topic",
  "Approve plan",
  "Writing the article",
  "Feeding back (agent)",
  "Feedback by agent",
  "Finished article",
];

/** 1-based stage number to its name. */
export function stageName(n: number): string {
  return STAGES[n - 1] ?? "Unknown stage";
}

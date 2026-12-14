import type { ModelInfo, StepUsage } from "@/api/types";

export const testModels: ModelInfo[] = [
  { id: "thinking", label: "Cloud thinker", local: false, use_for: ["thinking"] },
  { id: "fast", label: "Local fast", local: true, use_for: ["fast"] },
];

/**
 * Responses for the side reads the article screens make (models, settings, per-step usage),
 * or undefined for any other request. Use first in a test's fetch mock.
 */
export function metaResponse(req: Request, usage: StepUsage[] = []): Response | undefined {
  if (req.method !== "GET") return undefined;
  const path = new URL(req.url).pathname;
  if (path === "/api/models") return Response.json(testModels);
  if (path === "/api/settings") return Response.json({ word_target: 2000 });
  if (path === "/api/budget") return Response.json({ month: "2026-12", spent_usd: 0, cap_usd: null, state: "none" });
  if (/^\/api\/articles\/[^/]+\/usage$/.test(path)) return Response.json(usage);
  return undefined;
}

import type { Article, ArticleSummary } from "@/api/types";
import type { BadgeTone } from "@/components/Badge";
import { stageName } from "./stages";

export const LABEL = {
  cancel: "Cancel article",
  revert: "Keep previous version",
  retry: "Retry from last checkpoint",
  delete: "Delete",
  download: "Download .md",
  edit: "Edit article",
  start: "Start article",
} as const;

const BUSY = ["queued", "researching", "writing", "validating", "editing"];

/** The graph is in motion: no question is pending. */
export function isBusy(a: Pick<Article, "status">): boolean {
  return BUSY.includes(a.status);
}

type Row = Article | ArticleSummary;

function pendingKind(a: Row): string | null {
  if ("pending_kind" in a) return a.pending_kind;
  return a.pending_interrupt?.kind ?? null;
}

export function badge(a: Row): { text: string; tone: BadgeTone } {
  switch (a.status) {
    case "completed":
      return { text: "Completed", tone: "success" };
    case "needs_input":
      return pendingKind(a) === "plan_approval"
        ? { text: "Waiting: approve plan", tone: "action" }
        : { text: `Needs input: ${stageName(a.stage)}`, tone: "warning" };
    case "queued":
      return { text: "Queued", tone: "info" };
    case "researching": {
      const round = "research_round" in a ? a.research_round : 1;
      return { text: round > 1 ? `Researching, round ${round}` : "Researching topic…", tone: "info" };
    }
    case "writing":
      return { text: "Writing the article…", tone: "info" };
    case "validating":
      return { text: "Feeding back (agent)…", tone: "info" };
    case "editing":
      return { text: "edit_round" in a ? `Editing · round ${a.edit_round}` : "Editing", tone: "info" };
    case "failed":
      return { text: `Failed at ${stageName(a.failed_stage ?? a.stage)}`, tone: "warning" };
    case "cancelled":
      return { text: "Cancelled", tone: "neutral" };
  }
}

export interface Actions {
  reply: boolean;
  retry: boolean;
  revert: boolean;
  cancel: boolean;
  delete: boolean;
  download: boolean;
  primary: "retry" | "revert" | null;
}

export function actions(a: Row, inFlight: boolean): Actions {
  const busy = isBusy(a);
  const finished = a.completed_at != null;
  const idle = !inFlight;
  return {
    reply: !busy && idle && (a.status === "needs_input" || a.status === "completed"),
    retry: a.status === "failed" && idle,
    revert: finished && ["editing", "failed", "needs_input"].includes(a.status) && idle,
    cancel: !finished && a.status !== "cancelled" && idle,
    delete: !busy && idle,
    download: "article_md" in a ? a.article_md !== "" : a.word_count > 0,
    primary: a.status === "failed" ? (finished ? "revert" : "retry") : null,
  };
}

import { describe, expect, it } from "vitest";
import type { Status } from "@/api/types";
import { makeArticle, makeSummary } from "@/test/factories";
import { actions, badge, isBusy } from "./status";
import { STAGES, stageName } from "./stages";

const DONE = "2026-12-10T10:00:00Z";
const ALL: Status[] = [
  "queued", "researching", "needs_input", "writing", "validating",
  "completed", "editing", "failed", "cancelled",
];

describe("stages", () => {
  it("matches the backend names", () => {
    expect(STAGES).toEqual([
      "Researching topic", "Approve plan", "Writing the article",
      "Feeding back (agent)", "Feedback by agent", "Finished article",
    ]);
    expect(stageName(2)).toBe("Approve plan");
    expect(stageName(0)).toBe("Unknown stage");
    expect(stageName(7)).toBe("Unknown stage");
  });
});

describe("badge", () => {
  const q = (kind: string) => ({ kind, stage: 2, message: "", options: [], details: {} }) as never;
  const rows: [string, Parameters<typeof makeArticle>[0], string, string][] = [
    ["completed", { status: "completed" }, "Completed", "success"],
    ["plan", { status: "needs_input", pending_interrupt: q("plan_approval") }, "Waiting: approve plan", "action"],
    ["other input", { status: "needs_input", stage: 1, pending_interrupt: q("no_queries") }, "Needs input: Researching topic", "warning"],
    ["queued", { status: "queued" }, "Queued", "info"],
    ["researching", { status: "researching" }, "Researching topic…", "info"],
    ["round", { status: "researching", research_round: 3 }, "Researching, round 3", "info"],
    ["writing", { status: "writing" }, "Writing the article…", "info"],
    ["validating", { status: "validating" }, "Feeding back (agent)…", "info"],
    ["editing", { status: "editing", edit_round: 2 }, "Editing · round 2", "info"],
    ["failed", { status: "failed", stage: 3, failed_stage: 4 }, "Failed at Feeding back (agent)", "warning"],
    ["failed no stage", { status: "failed", stage: 3, failed_stage: null }, "Failed at Writing the article", "warning"],
    ["cancelled", { status: "cancelled" }, "Cancelled", "neutral"],
  ];
  it.each(rows)("%s", (_n, o, text, tone) => {
    expect(badge(makeArticle(o))).toEqual({ text, tone });
  });

  it("summary uses pending_kind and has no rounds", () => {
    expect(badge(makeSummary({ status: "needs_input", pending_kind: "plan_approval" })).text).toBe("Waiting: approve plan");
    expect(badge(makeSummary({ status: "needs_input", stage: 1, pending_kind: "all_walled" })).text).toBe("Needs input: Researching topic");
    expect(badge(makeSummary({ status: "editing" })).text).toBe("Editing");
    expect(badge(makeSummary({ status: "researching" })).text).toBe("Researching topic…");
  });
});

describe("isBusy", () => {
  it.each(ALL)("%s", (status) => {
    const busy = ["queued", "researching", "writing", "validating", "editing"].includes(status);
    expect(isBusy({ status })).toBe(busy);
  });
});

describe("actions", () => {
  it("a finished article never offers cancel", () => {
    for (const status of ALL) {
      expect(actions(makeArticle({ status, completed_at: DONE }), false).cancel).toBe(false);
    }
  });

  it("editing a finished article", () => {
    const a = actions(makeArticle({ status: "editing", completed_at: DONE }), false);
    expect(a).toMatchObject({ revert: true, reply: false, delete: false });
  });

  it("failed with completed_at", () => {
    const a = actions(makeArticle({ status: "failed", completed_at: DONE }), false);
    expect(a).toMatchObject({ primary: "revert", retry: true, revert: true });
  });

  it("failed without completed_at", () => {
    const a = actions(makeArticle({ status: "failed" }), false);
    expect(a).toMatchObject({ primary: "retry", revert: false, retry: true, cancel: true });
  });

  it("needs_input with completed_at offers revert, not cancel", () => {
    expect(actions(makeArticle({ status: "needs_input", completed_at: DONE }), false)).toMatchObject({
      revert: true, cancel: false,
    });
  });

  it("queued with completed_at offers revert, not cancel or delete", () => {
    expect(actions(makeArticle({ status: "queued", completed_at: DONE }), false)).toMatchObject({
      revert: true, cancel: false, delete: false,
    });
  });

  it("needs_input", () => {
    expect(actions(makeArticle({ status: "needs_input" }), false)).toMatchObject({
      reply: true, cancel: true, delete: true, primary: null,
    });
  });

  it("completed", () => {
    expect(actions(makeArticle({ status: "completed", completed_at: DONE, article_md: "x" }), false)).toMatchObject({
      reply: true, delete: true, download: true, cancel: false, revert: false,
    });
  });

  it("researching", () => {
    expect(actions(makeArticle({ status: "researching" }), false)).toMatchObject({
      reply: false, cancel: true, delete: false, retry: false,
    });
  });

  it("inFlight disables everything", () => {
    for (const status of ALL) {
      for (const completed_at of [null, DONE]) {
        const a = actions(makeArticle({ status, completed_at }), true);
        expect([a.reply, a.retry, a.revert, a.cancel, a.delete]).toEqual([false, false, false, false, false]);
      }
    }
  });

  it("cancelled only offers delete (and download with text)", () => {
    expect(actions(makeArticle({ status: "cancelled" }), false)).toEqual({
      reply: false, retry: false, revert: false, cancel: false, delete: true, download: false, primary: null,
    });
    expect(actions(makeArticle({ status: "cancelled", article_md: "text" }), false).download).toBe(true);
  });

  it("download on a summary follows word_count", () => {
    expect(actions(makeSummary({ word_count: 10 }), false).download).toBe(true);
    expect(actions(makeSummary({ word_count: 0 }), false).download).toBe(false);
  });
});

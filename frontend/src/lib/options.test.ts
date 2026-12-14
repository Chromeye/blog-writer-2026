import { describe, expect, it } from "vitest";
import type { Question } from "@/api/types";
import { makeArticle } from "@/test/factories";
import { lostReply, replyPlaceholder, visibleOptions } from "./options";

const opt = (id: string, extra = {}) => ({ id, label: id, ...extra });
const q = (kind: string, options: ReturnType<typeof opt>[], extra = {}) =>
  ({ kind, stage: 1, message: "", options, details: {}, ...extra }) as unknown as Question;

describe("visibleOptions", () => {
  it("keeps approve on a plan", () => {
    expect(visibleOptions(q("plan_approval", [opt("approve")])).map((o) => o.id)).toEqual(["approve"]);
  });
  it("drops cancel", () => {
    const o = visibleOptions(q("no_relevant_results", [opt("change_topic"), opt("retry"), opt("lower_cutoff"), opt("cancel")]));
    expect(o.map((x) => x.id)).toEqual(["change_topic", "retry", "lower_cutoff"]);
  });
  it.each([["write", false], ["write_with_feedback", false], ["analyser", true]])(
    "empty_output at %s keeps retry_no_thinking: %s",
    (retry_node, keeps) => {
      const ids = visibleOptions(q("empty_output", [opt("retry"), opt("retry_no_thinking"), opt("cancel")], { retry_node })).map((o) => o.id);
      expect(ids.includes("retry_no_thinking")).toBe(keeps);
    },
  );
  it("finished shows the agent review, never cancel", () => {
    expect(visibleOptions(q("finished", [opt("agent_review")])).map((o) => o.id)).toEqual(["agent_review"]);
    expect(visibleOptions(q("finished", [opt("cancel")]))).toEqual([]);
  });
});

describe("replyPlaceholder", () => {
  const ct = opt("change_topic", { needs_text: true });
  const ov = opt("override", { needs_text: true });
  it.each([
    [q("no_queries", []), ct, "New topic…"],
    [q("validator_empty", []), ov, "Your feedback for the writer…"],
    [q("plan_approval", []), null, "Feedback on the plan…"],
    [q("finished", []), null, "Tell me what to change…"],
    [q("max_cycles", []), null, "Reply…"],
    [null, null, "Reply…"],
  ])("%#", (question, armed, text) => {
    expect(replyPlaceholder(question, armed)).toBe(text);
  });
});

describe("lostReply", () => {
  const m = (role: string) => ({ id: 1, article_id: "a1", role, author: null, text: "", options: null, chosen_option: null, created_at: "" }) as never;
  const failed = makeArticle({ status: "failed" });
  it("failed with the user's reply before the backend's Failed at message", () => {
    expect(lostReply(failed, [m("agent"), m("user"), m("system")])).toBe(true);
  });
  it("failed with the user's reply last (server restart adds no message)", () => {
    expect(lostReply(failed, [m("agent"), m("user")])).toBe(true);
  });
  it("not when the agent spoke after the reply", () => {
    expect(lostReply(failed, [m("user"), m("agent"), m("system")])).toBe(false);
    expect(lostReply(failed, [m("system")])).toBe(false);
    expect(lostReply(failed, [])).toBe(false);
  });
  it("only for failed", () => {
    expect(lostReply(makeArticle({ status: "needs_input" }), [m("user")])).toBe(false);
  });
});

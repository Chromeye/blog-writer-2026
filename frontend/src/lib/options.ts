import type { Article, ChatMessage, Option, Question } from "@/api/types";

/** The option buttons the chat shows. Cancel is the action bar's job. */
export function visibleOptions(q: Question): Option[] {
  if (q.kind === "finished") return [];
  const hideNoThinking =
    q.kind === "empty_output" && (q.retry_node === "write" || q.retry_node === "write_with_feedback");
  return q.options.filter(
    (o) => o.id !== "cancel" && !(hideNoThinking && o.id === "retry_no_thinking"),
  );
}

export function replyPlaceholder(q: Question | null, armed: Option | null): string {
  if (armed?.id === "change_topic") return "New topic…";
  if (armed?.id === "override") return "Your feedback for the writer…";
  if (q?.kind === "plan_approval") return "Feedback on the plan…";
  if (q?.kind === "finished") return "Tell me what to change…";
  return "Reply…";
}

/**
 * The run may have failed before it used the user's last reply: the last message that is not
 * the backend's own `system` note ("Failed at …") is from the user.
 */
export function lostReply(a: Article, messages: ChatMessage[]): boolean {
  if (a.status !== "failed") return false;
  const last = messages.findLast((m) => m.role !== "system");
  return last?.role === "user";
}

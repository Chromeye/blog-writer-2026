import { detailsOf, pendingQuestion, type Article } from "@/api/types";
import { Markdown } from "@/components/Markdown";
import { Collapsed } from "./sections/Banner";

/** Whether the kept feedback made it into this version; null when unknown (no finished question). */
function feedbackNote(article: Article): string | null {
  const q = pendingQuestion(article);
  if (q?.kind !== "finished") return null;
  return detailsOf(q).reached_max_feedbacks
    ? "Not applied: the validator stopped at the feedback limit."
    : "Applied in this version.";
}

/** Closed panels below a finished article: the approved plan and the last validator feedback. */
export function ArticleNotes({ article }: { article: Article }) {
  const plan = article.plan_md;
  const feedback = article.kept_feedback_md;
  if (plan === "" && feedback === "") return null;
  const note = feedbackNote(article);
  return (
    <div className="space-y-4">
      {plan !== "" && (
        <Collapsed title="Approved plan">
          <Markdown>{plan}</Markdown>
        </Collapsed>
      )}
      {feedback !== "" && (
        <Collapsed title="Last validator feedback">
          {note && <p className="mb-2 text-[14px] text-muted">{note}</p>}
          <p className="whitespace-pre-wrap text-[15px] text-body2">{feedback}</p>
        </Collapsed>
      )}
    </div>
  );
}

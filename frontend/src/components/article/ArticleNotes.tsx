import { detailsOf, pendingQuestion, type Article } from "@/api/types";
import { Markdown } from "@/components/Markdown";
import { Collapsed } from "./sections/Banner";

/** " (applied)" / " (not applied)" from the finished question; nothing while there is none
 * (an edit pass is running or failed). */
function appliedMark(article: Article): string {
  const q = pendingQuestion(article);
  if (q?.kind !== "finished") return "";
  return detailsOf(q).reached_max_feedbacks ? " (not applied)" : " (applied)";
}

/** Closed panels below a finished article: the approved plan and the last validator feedback. */
export function ArticleNotes({ article }: { article: Article }) {
  const plan = article.plan_md;
  // `?? ""`: an API older than the kept_feedback_md column sends no such field.
  const feedback = article.kept_feedback_md ?? "";
  if (plan === "" && feedback === "") return null;
  return (
    <div className="space-y-4">
      {plan !== "" && (
        <Collapsed title="Approved plan">
          <Markdown>{plan}</Markdown>
        </Collapsed>
      )}
      {feedback !== "" && (
        <Collapsed title={`Last validator feedback${appliedMark(article)}`}>
          <p className="whitespace-pre-wrap text-[15px] text-body2">{feedback}</p>
        </Collapsed>
      )}
    </div>
  );
}

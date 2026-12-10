import { Markdown } from "@/components/Markdown";
import { Banner } from "./Banner";

/** A draft article, with the feedback it got (if any). */
export function DraftSection({
  title = "Draft",
  draft,
  feedback,
  feedbackTitle = "Feedback so far",
}: {
  title?: string;
  draft: string;
  feedback: string;
  feedbackTitle?: string;
}) {
  return (
    <section className="space-y-4">
      {draft !== "" && (
        <div className="space-y-2">
          <h2 className="font-heading text-xl font-bold text-ink">{title}</h2>
          <Markdown>{draft}</Markdown>
        </div>
      )}
      {feedback !== "" && (
        <Banner tone="warning">
          <div className="font-semibold">{feedbackTitle}</div>
          <p className="mt-1 whitespace-pre-wrap">{feedback}</p>
        </Banner>
      )}
    </section>
  );
}

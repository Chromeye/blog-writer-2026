import Link from "next/link";
import { Markdown } from "@/components/Markdown";
import { formatInt } from "@/lib/format";
import { Banner, Collapsed } from "./Banner";

type Props = {
  id: string;
  wordCount: number;
  article: string;
  plan: string;
  reachedMax: boolean;
  lastFeedback: string;
};

export function CompletedSection({ id, wordCount, article, plan, reachedMax, lastFeedback }: Props) {
  return (
    <div className="space-y-4">
      <Banner tone="success">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="font-semibold">
            {`Completed · ${formatInt(wordCount)} words${reachedMax ? " · validator stopped at the feedback limit" : ""}`}
          </span>
          <Link href={`/articles/${id}/view`} className="font-semibold underline">
            Open in Article View
          </Link>
        </div>
      </Banner>
      {plan !== "" && (
        <Collapsed title="Approved plan">
          <Markdown>{plan}</Markdown>
        </Collapsed>
      )}
      {lastFeedback !== "" && (
        <Banner tone="warning">
          <div className="font-semibold">Last validator feedback (not applied)</div>
          <p className="mt-1 whitespace-pre-wrap">{lastFeedback}</p>
        </Banner>
      )}
      <Markdown>{article}</Markdown>
    </div>
  );
}

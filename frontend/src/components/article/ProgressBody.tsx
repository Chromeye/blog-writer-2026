import type { Article, ChatMessage, Question } from "@/api/types";
import { detailsOf, pendingQuestion } from "@/api/types";
import { Markdown } from "@/components/Markdown";
import { stageName } from "@/lib/stages";
import { lostReply } from "@/lib/options";
import { Banner, Collapsed } from "./sections/Banner";
import { CancelledBanner } from "./sections/CancelledBanner";
import { CompletedSection } from "./sections/CompletedSection";
import { DraftSection } from "./sections/DraftSection";
import { EmptyOutput } from "./sections/EmptyOutput";
import { FailedBanner } from "./sections/FailedBanner";
import { MaxCycles } from "./sections/MaxCycles";
import { PlanSection } from "./sections/PlanSection";
import { SearchFailure } from "./sections/SearchFailure";
import { ValidatorEmpty } from "./sections/ValidatorEmpty";

function PlanCollapsed({ plan }: { plan: string }) {
  if (plan === "") return null;
  return (
    <Collapsed title="Plan">
      <Markdown>{plan}</Markdown>
    </Collapsed>
  );
}

function Question({ article, q }: { article: Article; q: Question }) {
  switch (q.kind) {
    case "plan_approval": {
      const d = detailsOf(q);
      return <PlanSection plan={d.plan} draft={d.draft} sources={d.sources} wordTarget={d.word_target} />;
    }
    case "no_relevant_results":
      return <SearchFailure message={q.message} details={detailsOf(q)} />;
    case "all_walled":
      return <SearchFailure message={q.message} details={detailsOf(q)} />;
    case "no_queries":
      return <Banner tone="warning">{q.message}</Banner>;
    case "max_cycles":
      return <MaxCycles message={q.message} questions={detailsOf(q).questions ?? []} />;
    case "empty_output":
      return <EmptyOutput message={q.message} plan={article.plan_md} />;
    case "validator_empty": {
      const d = detailsOf(q);
      return (
        <ValidatorEmpty message={q.message} plan={article.plan_md} draft={d.draft} feedback={d.feedback} />
      );
    }
    case "finished": {
      const d = detailsOf(q);
      return (
        <CompletedSection
          id={article.id}
          wordCount={article.word_count}
          article={article.article_md}
          plan={article.plan_md}
          reachedMax={d.reached_max_feedbacks}
          lastFeedback={d.last_validator_feedback}
        />
      );
    }
  }
}

export function ProgressBody({ article, messages }: { article: Article; messages: ChatMessage[] }) {
  const q = pendingQuestion(article);
  switch (article.status) {
    case "needs_input":
      return q ? <Question article={article} q={q} /> : null;
    case "completed":
      return q?.kind === "finished" ? (
        <Question article={article} q={q} />
      ) : (
        <CompletedSection
          id={article.id}
          wordCount={article.word_count}
          article={article.article_md}
          plan={article.plan_md}
          reachedMax={false}
          lastFeedback=""
        />
      );
    case "writing":
    case "validating":
    case "editing":
      return (
        <div className="space-y-4">
          <PlanCollapsed plan={article.plan_md} />
          <DraftSection draft={article.article_md} feedback={article.last_feedback_md} />
        </div>
      );
    case "failed":
      return (
        <FailedBanner
          stage={stageName(article.failed_stage ?? article.stage)}
          error={article.error}
          afterCompletion={article.completed_at != null}
          lostReply={lostReply(article, messages)}
        />
      );
    case "cancelled":
      return <CancelledBanner />;
    default:
      return <PlanCollapsed plan={article.plan_md} />;
  }
}

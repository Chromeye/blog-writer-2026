import type { components, paths } from "@/api/schema";

type S = components["schemas"];

export type Article = S["Article"];
export type ArticleSummary = S["ArticleSummary"];
export type ChatMessage = S["ChatMessage"];
export type ArticleDetail = S["ArticleDetail"];
export type ArticleList = S["ArticleList"];
export type Counters = S["Counters"];
export type AppSettings = S["AppSettings"];
export type ModelInfo = S["ModelInfo"];
export type UsageReport = S["UsageReport"];
export type BudgetReport = S["BudgetReport"];
export type PendingQuestion = S["PendingQuestion"];
export type Option = S["Option"];
export type Source = S["Source"];
export type StepUsage = S["StepUsage"];
export type Status = Article["status"];
export type Sort = NonNullable<
  NonNullable<paths["/api/articles"]["get"]["parameters"]["query"]>["sort"]
>;
export type QuestionKind = PendingQuestion["kind"];

/** `Option.id` is a plain string in the backend; these are the ids it sends. */
export type OptionId =
  | "approve"
  | "change_topic"
  | "retry"
  | "retry_no_thinking"
  | "lower_cutoff"
  | "write_anyway"
  | "one_more_round"
  | "override"
  | "finish"
  | "cancel";

export type PlanDetails = {
  plan: string;
  draft: number;
  sources: number;
  word_target: number;
};
export type NoRelevantDetails = {
  cutoff: number;
  total_results: number;
  best: Source[];
  queries: string[];
};
export type AllWalledDetails = { urls: string[]; queries: string[] };
export type MaxCyclesDetails = { rounds: number; questions: string[] };
export type ValidatorEmptyDetails = { draft: string; feedback: string };
export type FinishedDetails = {
  reached_max_feedbacks: boolean;
  last_validator_feedback: string;
};

export type DetailsByKind = {
  plan_approval: PlanDetails;
  no_queries: Record<string, never>;
  no_relevant_results: NoRelevantDetails;
  all_walled: AllWalledDetails;
  max_cycles: MaxCyclesDetails;
  empty_output: Record<string, never>;
  validator_empty: ValidatorEmptyDetails;
  finished: FinishedDetails;
};

/** A pending question whose `details` type follows its `kind`. */
export type Question = {
  [K in QuestionKind]: Omit<PendingQuestion, "kind" | "details"> & {
    kind: K;
    details: DetailsByKind[K];
  };
}[QuestionKind];

/** The question's `details`, typed by its `kind`. */
export function detailsOf<K extends QuestionKind>(
  q: Extract<Question, { kind: K }>,
): DetailsByKind[K] {
  return q.details as DetailsByKind[K];
}

export function pendingQuestion(a: Article): Question | null {
  return (a.pending_interrupt as Question | null) ?? null;
}

export type StreamEvent =
  | { type: "snapshot"; data: ArticleDetail }
  | { type: "article"; data: Article }
  | { type: "chat"; data: ChatMessage }
  | { type: "progress"; data: { text: string } }
  | { type: "deleted" };

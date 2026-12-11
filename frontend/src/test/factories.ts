import type { Article, ArticleSummary, ChatMessage } from "@/api/types";

export function makeArticle(overrides: Partial<Article> = {}): Article {
  return {
    id: "a1",
    title: "A title",
    topic: "A topic",
    company: "streameye",
    author: "Nick",
    status: "researching",
    stage: 1,
    research_round: 1,
    pending_interrupt: null,
    failed_stage: null,
    error: null,
    progress_note: "",
    plan_md: "",
    article_md: "",
    last_feedback_md: "",
    kept_feedback_md: "",
    word_count: 0,
    sources: [],
    edit_round: 0,
    thinking_model: "thinking",
    fast_model: "fast",
    cost_usd: 0,
    input_tokens: 0,
    output_tokens: 0,
    created_at: "2026-12-10T09:00:00Z",
    updated_at: "2026-12-10T09:00:00Z",
    completed_at: null,
    ...overrides,
  } as Article;
}

export function makeSummary(overrides: Partial<ArticleSummary> = {}): ArticleSummary {
  return {
    id: "a1",
    title: "A title",
    company: "streameye",
    author: "Nick",
    status: "researching",
    stage: 1,
    failed_stage: null,
    pending_kind: null,
    word_count: 0,
    cost_usd: 0,
    created_at: "2026-12-10T09:00:00Z",
    updated_at: "2026-12-10T09:00:00Z",
    completed_at: null,
    ...overrides,
  } as ArticleSummary;
}

export function makeMessage(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: 1,
    article_id: "a1",
    role: "agent",
    author: null,
    text: "Hello",
    options: [],
    chosen_option: null,
    created_at: "2026-12-10T09:00:00Z",
    ...overrides,
  } as ChatMessage;
}

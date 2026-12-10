import type { Article, ArticleDetail, ChatMessage, StreamEvent } from "@/api/types";

export interface LiveState {
  detail: ArticleDetail | null;
  progress: string[];
  deleted: boolean;
}

const PROGRESS_KEEP = 50;

/** `next` was written before `cur` (compared as times): it must not replace `cur`. */
export function isOlder(next: Pick<Article, "updated_at">, cur: Pick<Article, "updated_at">): boolean {
  return new Date(next.updated_at).getTime() < new Date(cur.updated_at).getTime();
}

/** The newer of two versions of an article; `next` on a tie. */
function newer(cur: Article | undefined, next: Article): Article {
  return cur && isOlder(next, cur) ? cur : next;
}

/** Unique by `id` (first wins), ordered by `id`. */
function dedupe(messages: ChatMessage[]): ChatMessage[] {
  const seen = new Map<number, ChatMessage>();
  for (const m of messages) if (!seen.has(m.id)) seen.set(m.id, m);
  return [...seen.values()].sort((a, b) => a.id - b.id);
}

export function applyEvent(s: LiveState, e: StreamEvent): LiveState {
  switch (e.type) {
    case "snapshot":
      return {
        ...s,
        detail: { article: newer(s.detail?.article, e.data.article), messages: dedupe(e.data.messages) },
      };
    case "article":
      if (!s.detail || isOlder(e.data, s.detail.article)) return s;
      return { ...s, detail: { ...s.detail, article: e.data } };
    case "chat":
      if (!s.detail) return s;
      if (s.detail.messages.some((m) => m.id === e.data.id)) return s;
      return {
        ...s,
        detail: { ...s.detail, messages: dedupe([...s.detail.messages, e.data]) },
      };
    case "progress":
      return { ...s, progress: [...s.progress, e.data.text].slice(-PROGRESS_KEEP) };
    case "deleted":
      return { ...s, deleted: true };
  }
}

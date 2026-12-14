"use client";

import { ApiError } from "@/api/client";
import { useCancel, useDelete, useRetry, useRevert } from "@/api/queries";
import type { Article, ArticleSummary } from "@/api/types";
import { actions, LABEL } from "@/lib/status";
import { Button } from "./Button";
import { ConfirmButton } from "./ConfirmButton";
import { useBudgetBlocked } from "@/hooks/useBudgetBlocked";

type Props = {
  article: Article | ArticleSummary;
  inFlight: boolean;
  run: <T>(p: Promise<T>) => Promise<T>;
  onError: (messages: string[]) => void;
};

/** The article-level buttons (Decision 12). Which ones show comes from `actions()`. */
export function ArticleActions({ article, inFlight, run, onError }: Props) {
  const retry = useRetry(article.id);
  const revert = useRevert(article.id);
  const cancel = useCancel(article.id);
  const del = useDelete(article.id);
  const a = actions(article, inFlight);
  // List rows (summaries) carry no models: there the server's 409 explains a refusal.
  const blocked = useBudgetBlocked("thinking_model" in article ? [article.thinking_model, article.fast_model] : []);

  const go = (p: Promise<unknown>) => {
    run(p).catch((e: unknown) =>
      onError(e instanceof ApiError ? e.messages : ["Something went wrong"]),
    );
  };


  return (
    <div className="flex flex-wrap items-center gap-2">
      {article.status === "failed" && (
        <Button
          variant={a.primary === "retry" ? "primary" : "secondary"}
          disabled={!a.retry || blocked}
          onClick={() => go(retry.mutateAsync())}
        >
          {LABEL.retry}
        </Button>
      )}
      {article.completed_at != null && article.status !== "completed" && article.status !== "cancelled" && (
        <ConfirmButton
          label={LABEL.revert}
          variant={a.primary === "revert" ? "primary" : "secondary"}
          confirmText="Drop the changes in progress and keep the last finished version?"
          confirmLabel={LABEL.revert}
          disabled={!a.revert}
          onConfirm={() => go(revert.mutateAsync())}
        />
      )}
      {article.completed_at == null && article.status !== "cancelled" && (
        <ConfirmButton
          label={LABEL.cancel}
          variant="danger-text"
          confirmText="Cancel this article? It stops and can't be resumed."
          confirmLabel={LABEL.cancel}
          disabled={!a.cancel}
          onConfirm={() => go(cancel.mutateAsync())}
        />
      )}
      <ConfirmButton
        label={LABEL.delete}
        variant="danger-text"
        confirmText="Delete this article for everyone?"
        confirmLabel="Delete"
        disabled={!a.delete}
        onConfirm={() => go(del.mutateAsync())}
      />
    </div>
  );
}

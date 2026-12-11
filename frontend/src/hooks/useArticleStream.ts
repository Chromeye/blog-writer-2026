"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { apiUrl } from "@/api/client";
import type { ArticleDetail, StreamEvent } from "@/api/types";
import { applyEvent, type LiveState } from "@/lib/stream";

export type Connection = "open" | "connecting" | "closed";

type View = { id: string; progress: string[]; deleted: boolean; connection: Connection };

const initial: LiveState = { detail: null, progress: [], deleted: false };
const CLOSED = 2; // EventSource.CLOSED

const defaultSource = (url: string) => new EventSource(url);

/**
 * Keeps the `["article", id]` query cache current from the article's SSE stream.
 * The stream's snapshot replaces article and messages; chat is deduped by id.
 */
export function useArticleStream(
  id: string,
  opts: { eventSource?: (url: string) => EventSource } = {},
): { progress: string[]; deleted: boolean; connection: Connection } {
  const qc = useQueryClient();
  const open = opts.eventSource ?? defaultSource;
  const [view, setView] = useState<View>({ id, progress: [], deleted: false, connection: "connecting" });

  useEffect(() => {
    // State lives in this closure, so it starts fresh for every id.
    let live = initial;
    let connection: Connection = "connecting";
    const publish = () =>
      setView({ id, progress: live.progress, deleted: live.deleted, connection });
    publish();

    const es = open(apiUrl(`/api/articles/${id}/events`));
    const refetch = () => void qc.invalidateQueries({ queryKey: ["article", id] });

    (["snapshot", "article", "chat", "progress", "deleted"] as const).forEach((type) =>
      es.addEventListener(type, (ev) => {
        let event: StreamEvent;
        try {
          const raw = (ev as MessageEvent<string>).data;
          event = { type, data: raw ? JSON.parse(raw) : undefined } as StreamEvent;
        } catch {
          // A bad body: recover the article over REST rather than stay stale.
          refetch();
          return;
        }
        // Build on the query cache: a mutation may have written a newer article there.
        const before = qc.getQueryData<ArticleDetail>(["article", id]) ?? live.detail;
        live = applyEvent({ ...live, detail: before }, event);
        if (live.detail && live.detail !== before) qc.setQueryData(["article", id], live.detail);
        if (type === "snapshot") connection = "open";
        if (type === "deleted") {
          es.close();
          connection = "closed";
        }
        publish();
      }),
    );
    es.onerror = () => {
      if (es.readyState === CLOSED) {
        connection = "closed";
        // One refetch surfaces a 404 for an article that is gone.
        refetch();
      } else {
        connection = "connecting";
      }
      publish();
    };
    return () => es.close();
    // `open` is a plain factory; a new function each render must not reconnect.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, qc]);

  // Until the effect has run for a new id, show the fresh state, not the old id's.
  return view.id === id
    ? { progress: view.progress, deleted: view.deleted, connection: view.connection }
    : { progress: [], deleted: false, connection: "connecting" };
}

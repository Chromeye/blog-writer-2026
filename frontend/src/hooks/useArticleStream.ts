"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useReducer, useState } from "react";
import { apiUrl } from "@/api/client";
import type { StreamEvent } from "@/api/types";
import { applyEvent, type LiveState } from "@/lib/stream";

export type Connection = "open" | "connecting" | "closed";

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
  const [live, dispatch] = useReducer(applyEvent, initial);
  const [connection, setConnection] = useState<Connection>("connecting");

  useEffect(() => {
    const es = open(apiUrl(`/api/articles/${id}/events`));
    const handle = (e: StreamEvent) => dispatch(e);
    const on = <T extends StreamEvent["type"]>(type: T) =>
      es.addEventListener(type, (ev) => {
        const raw = (ev as MessageEvent<string>).data;
        const data = raw ? JSON.parse(raw) : undefined;
        handle({ type, data } as StreamEvent);
        if (type === "snapshot") setConnection("open");
        if (type === "deleted") {
          es.close();
          setConnection("closed");
        }
      });
    (["snapshot", "article", "chat", "progress", "deleted"] as const).forEach(on);
    es.onerror = () => {
      if (es.readyState === CLOSED) {
        setConnection("closed");
        // One refetch surfaces a 404 for an article that is gone.
        void qc.invalidateQueries({ queryKey: ["article", id] });
      } else {
        setConnection("connecting");
      }
    };
    return () => es.close();
    // `open` is a plain factory; a new function each render must not reconnect.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, qc]);

  useEffect(() => {
    if (live.detail) qc.setQueryData(["article", id], live.detail);
  }, [live.detail, id, qc]);

  return { progress: live.progress, deleted: live.deleted, connection };
}

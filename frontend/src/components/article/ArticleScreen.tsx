"use client";

import { ChatPanel } from "@/components/chat/ChatPanel";
import { ArticleForm } from "./ArticleForm";
import { ArticleLoadGate } from "./ArticleLoadGate";
import { LiveProgress } from "./LiveProgress";
import { ProgressBody } from "./ProgressBody";
import { ProgressHeader, RunDetails } from "./ProgressHeader";

const panel = "rounded-xl border border-border bg-surface p-6";

export function ArticleScreen({
  id,
  eventSource,
}: {
  id: string;
  eventSource?: (url: string) => EventSource;
}) {
  return (
    <ArticleLoadGate id={id} eventSource={eventSource}>
      {({ article, messages, progress, inFlight, run }) => (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
          <section aria-label="Progress" className={`${panel} space-y-6`}>
            <ProgressHeader article={article} inFlight={inFlight} run={run} />
            <LiveProgress article={article} progress={progress} />
            <RunDetails article={article} />
            <ProgressBody article={article} messages={messages} />
          </section>
          <aside aria-label="Article" className="flex flex-col gap-6">
            <ArticleForm mode="readonly" article={article} />
            <ChatPanel article={article} messages={messages} inFlight={inFlight} run={run} />
          </aside>
        </div>
      )}
    </ArticleLoadGate>
  );
}

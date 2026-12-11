"use client";

import Link from "next/link";
import { useId, useRef, useState, type KeyboardEvent } from "react";
import { apiUrl } from "@/api/client";
import type { Article } from "@/api/types";
import { ArticleActions } from "@/components/ArticleActions";
import { Badge } from "@/components/Badge";
import { ChatPanel } from "@/components/chat/ChatPanel";
import { Markdown } from "@/components/Markdown";
import { companyLabel, formatCost, formatDate, formatInt } from "@/lib/format";
import { actions, badge, LABEL } from "@/lib/status";
import { ArticleDetails } from "./ArticleDetails";
import { ArticleNotes } from "./ArticleNotes";
import { ArticleLoadGate, type GateState } from "./ArticleLoadGate";

type Tab = "details" | "chat";

/** The body without a leading `# Title` that repeats the article title (the page shows the title already). */
export function withoutTitleHeading(md: string, title: string): string {
  const m = /^\s*#[ \t]+(.*?)[ \t#]*(?:\n|$)/.exec(md);
  if (!m || m[1].trim().toLowerCase() !== title.trim().toLowerCase()) return md;
  return md.slice(m[0].length).replace(/^\s*\n/, "");
}

const TABS: { id: Tab; label: string }[] = [
  { id: "details", label: "Details" },
  { id: "chat", label: "Edit chat" },
];

function TabBar({ tab, onChange, ids }: { tab: Tab; onChange: (t: Tab) => void; ids: Record<Tab, string> }) {
  const refs = useRef<Record<Tab, HTMLButtonElement | null>>({ details: null, chat: null });
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const next: Tab = tab === "details" ? "chat" : "details";
    onChange(next);
    refs.current[next]?.focus();
  };
  return (
    <div role="tablist" aria-label="Article panel" className="flex gap-1 border-b border-border">
      {TABS.map((t) => (
        <button
          key={t.id}
          ref={(el) => {
            refs.current[t.id] = el;
          }}
          type="button"
          role="tab"
          id={`${ids[t.id]}-tab`}
          aria-selected={tab === t.id}
          aria-controls={tab === t.id ? ids[t.id] : undefined}
          tabIndex={tab === t.id ? 0 : -1}
          onClick={() => onChange(t.id)}
          onKeyDown={onKey}
          className={`min-h-11 border-b-[3px] px-4 text-[15px] font-bold text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-link ${tab === t.id ? "border-brand" : "border-transparent"}`}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

const barLink =
  "inline-flex min-h-11 items-center justify-center rounded-control border border-border-input bg-surface px-4 text-[15px] font-semibold text-ink hover:bg-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-link";

function Body({ article, messages, inFlight, run }: GateState) {
  // null = follow the status: the chat opens by itself while an edit pass runs or a question is pending.
  const [chosen, setChosen] = useState<Tab | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  // A new question reopens the chat even if the user closed it earlier in the edit pass.
  const [lastStatus, setLastStatus] = useState(article.status);
  if (article.status !== lastStatus) {
    setLastStatus(article.status);
    if (article.status === "needs_input") setChosen(null);
  }
  const tab: Tab = chosen ?? (article.status === "editing" || article.status === "needs_input" ? "chat" : "details");
  const open = tab === "chat";
  const base = useId();
  const ids: Record<Tab, string> = { details: `${base}-details`, chat: `${base}-chat` };
  const b = badge(article);
  const a = actions(article, inFlight);
  const unfinished = article.article_md === "";

  const meta = [
    formatDate(article.completed_at ?? article.created_at),
    article.author,
    `${formatInt(article.word_count)} words`,
    companyLabel(article.company),
    `Spend ${formatCost(article.cost_usd)}`,
  ].join(" · ");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Link href="/" className="mr-auto inline-flex min-h-11 items-center text-[15px] font-semibold text-link underline">
          ← All articles
        </Link>
        {a.download && (
          <a href={apiUrl(`/api/articles/${article.id}/export.md`)} download className={barLink}>
            {LABEL.download}
          </a>
        )}
        {!unfinished && (
          <button
            type="button"
            aria-pressed={open}
            onClick={() => setChosen(open ? "details" : "chat")}
            className={`${barLink} aria-pressed:border-ink aria-pressed:bg-subtle`}
          >
            {LABEL.edit}
          </button>
        )}
        <ArticleActions article={article} inFlight={inFlight} run={run} onError={setErrors} />
      </div>
      {errors.length > 0 && (
        <div role="alert" className="text-[14px] text-action-tint-text">
          {errors.map((m) => (
            <p key={m}>{m}</p>
          ))}
        </div>
      )}
      <div className={`grid items-start gap-6 ${unfinished ? "" : "min-[1344px]:grid-cols-[minmax(0,1fr)_380px]"}`}>
        <div className="min-w-0 space-y-4">
          <article className="rounded-xl border border-border bg-surface p-6 sm:p-8">
            {unfinished ? (
              <div className="space-y-3 text-center">
                <p className="text-[15px] text-ink">This article isn&apos;t finished yet.</p>
                <Link
                  href={`/articles/${article.id}`}
                  className="inline-flex min-h-11 items-center text-[15px] font-semibold text-link underline"
                >
                  Open the article in progress
                </Link>
              </div>
            ) : (
              <>
                {/* Cover. From 1024px: the wide image (1118×220), 220px tall, right-aligned so cropping
                    takes the left side, where the subject isn't. Below 1024px: the 2:1 image (720×360)
                    in a 2:1 box, which stays at or under its natural size there. Separate from the
                    1344px two-column switch on the grid above. */}
                <picture>
                  <source media="(min-width: 1024px)" srcSet="/article-title-image-1.jpg" width={1118} height={220} />
                  <img
                    src="/article-title-image-2.jpg"
                    alt=""
                    width={720}
                    height={360}
                    className="mb-6 block aspect-[2/1] h-auto w-full rounded-xl bg-subtle object-cover min-[1024px]:aspect-auto min-[1024px]:h-[220px] min-[1024px]:object-right"
                  />
                </picture>
                <Badge tone={b.tone}>{b.text}</Badge>
                <h1 className="mt-3 font-heading text-3xl font-bold tracking-tight">{article.title}</h1>
                <p className="mt-2 mb-6 text-[14px] text-muted">{meta}</p>
                <Markdown>{withoutTitleHeading(article.article_md, article.title)}</Markdown>
              </>
            )}
          </article>
          {!unfinished && <ArticleNotes article={article as Article} />}
        </div>
        {!unfinished && (
          <div className="flex min-h-0 flex-col gap-4 min-[1344px]:sticky min-[1344px]:top-6 min-[1344px]:max-h-[calc(100vh-3rem)]">
            <TabBar tab={tab} onChange={setChosen} ids={ids} />
            {open ? (
              <div
                role="tabpanel"
                id={ids.chat}
                aria-labelledby={`${ids.chat}-tab`}
                className="flex min-h-0 flex-1 flex-col"
              >
                <ChatPanel
                  article={article as Article}
                  messages={messages}
                  inFlight={inFlight}
                  run={run}
                  onClose={() => setChosen("details")}
                />
              </div>
            ) : (
              <div
                role="tabpanel"
                id={ids.details}
                aria-labelledby={`${ids.details}-tab`}
                className="min-h-0 overflow-y-auto rounded-xl border border-border bg-surface p-5"
              >
                <ArticleDetails article={article as Article} />
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export function ArticleView({
  id,
  eventSource,
}: {
  id: string;
  eventSource?: (url: string) => EventSource;
}) {
  return (
    <ArticleLoadGate id={id} eventSource={eventSource}>
      {(s) => <Body {...s} />}
    </ArticleLoadGate>
  );
}

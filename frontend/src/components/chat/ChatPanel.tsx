"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { useReply } from "@/api/queries";
import { pendingQuestion, type Article, type ChatMessage, type Option } from "@/api/types";
import { useBudgetBlocked } from "@/hooks/useBudgetBlocked";
import { useStoredAuthor } from "@/hooks/useStoredAuthor";
import { BLOCKED_NOTE, FREE_OPTIONS } from "@/lib/budget";
import { replyPlaceholder, visibleOptions } from "@/lib/options";
import { actions, badge, isBusy } from "@/lib/status";
import { ChatBubble, OptionButtons, WorkingBubble } from "./ChatBubble";
import { ReplyBox } from "./ReplyBox";

/** Answers the agent's pending question. Cancel, Retry, Keep previous version and Delete live in the action bar. */
export function ChatPanel({
  article,
  messages,
  inFlight,
  run,
  onClose,
}: {
  article: Article;
  messages: ChatMessage[];
  inFlight: boolean;
  run: <T>(p: Promise<T>) => Promise<T>;
  onClose?: () => void;
}) {
  const reply = useReply(article.id);
  const stored = useStoredAuthor();
  const [text, setText] = useState("");
  const [armedState, setArmedState] = useState<{ id: string; key: string } | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const sending = useRef(false);
  const scroller = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  const sorted = [...messages].sort((a, b) => a.id - b.id);
  const can = actions(article, inFlight).reply;
  const blocked = useBudgetBlocked([article.thinking_model, article.fast_model]);
  const question = pendingQuestion(article);
  const options = question ? visibleOptions(question) : [];
  // An arming belongs to the question it was made on.
  const questionKey = question ? `${question.kind}:${options.map((o) => o.id).join(",")}` : "";
  const armed =
    armedState && armedState.key === questionKey ? (options.find((o) => o.id === armedState.id) ?? null) : null;
  const lastAgent = sorted.findLast((m) => m.role === "agent");
  const showButtons = question !== null;
  const busyNow = isBusy(article);
  const working = busyNow && sorted.at(-1)?.role !== "agent";

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [sorted.length, working]);

  async function send(body: { option?: string; text?: string }) {
    if (sending.current) return false;
    sending.current = true;
    setErrors([]);
    try {
      await run(reply.mutateAsync({ ...body, author: stored || undefined }));
      return true;
    } catch (e) {
      setErrors(e instanceof ApiError ? e.messages : ["Something went wrong"]);
      input.current?.focus();
      return false;
    } finally {
      sending.current = false;
    }
  }

  async function pick(o: Option) {
    if (o.needs_text) {
      setErrors([]);
      setArmedState(armed?.id === o.id ? null : { id: o.id, key: questionKey });
      return;
    }
    await send({ option: o.id });
  }

  async function submit() {
    const t = text.trim();
    if (!can || t === "") return;
    const ok = await send(armed ? { option: armed.id, text: t } : { text: t });
    if (ok) {
      setText("");
      setArmedState(null);
    }
  }

  function chosenLabel(i: number): string | null {
    const m = sorted[i];
    if (m.role !== "user" || !m.chosen_option) return null;
    const prev = sorted.slice(0, i).findLast((x) => x.role === "agent");
    return prev?.options?.find((o) => o.id === m.chosen_option)?.label ?? m.chosen_option;
  }

  return (
    <aside className="flex min-h-0 flex-col rounded-panel border border-border bg-surface">
      <div className="flex items-center justify-between border-b border-border px-5 py-3.5 font-bold">
        Chat
        {onClose ? (
          <button
            type="button"
            aria-label="Close chat"
            onClick={onClose}
            className="flex size-8 items-center justify-center rounded-control text-muted hover:bg-subtle"
          >
            <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M3.5 3.5l9 9M12.5 3.5l-9 9" />
            </svg>
          </button>
        ) : null}
      </div>
      <div
        ref={scroller}
        className="flex min-h-0 flex-1 flex-col gap-3.5 overflow-y-auto px-5 py-4 text-[15px] leading-[1.45]"
      >
        {sorted.map((m, i) => (
          <ChatBubble key={m.id} message={m} chosen={chosenLabel(i)}>
            {showButtons && m.id === lastAgent?.id && options.length > 0 ? (
              <OptionButtons options={options} armedId={armed?.id ?? null} isDisabled={(id) => inFlight || !can || (blocked && !FREE_OPTIONS.includes(id))}
                onPick={pick}
              />
            ) : null}
          </ChatBubble>
        ))}
        {working ? <WorkingBubble text={article.progress_note || badge(article).text} /> : null}
      </div>
      {blocked ? <p className="border-t border-border px-5 pt-3 text-[13px] text-action-tint-text">{BLOCKED_NOTE}</p> : null}
      <ReplyBox
        value={text}
        onChange={(v) => {
          setErrors([]);
          setText(v);
        }}
        inputRef={input}
        onSend={submit}
        placeholder={replyPlaceholder(question, armed)}
        disabled={!can || blocked}
        sending={inFlight}
        busy={busyNow}
        armed={armed}
        onDisarm={() => {
          setErrors([]);
          setArmedState(null);
        }}
        errors={errors}
      />
    </aside>
  );
}

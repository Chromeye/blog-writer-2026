import type { ReactNode } from "react";
import type { ChatMessage, Option } from "@/api/types";

const label = "text-xs font-bold";

export function ChatBubble({
  message,
  chosen,
  children,
}: {
  message: ChatMessage;
  /** Label of the option the user picked, shown under their bubble. */
  chosen?: string | null;
  /** Option buttons, rendered inside an agent bubble under its text. */
  children?: ReactNode;
}) {
  if (message.role === "system") {
    return <p className="text-center text-[13px] text-muted">{message.text}</p>;
  }
  if (message.role === "user") {
    return (
      <div className="flex max-w-[92%] flex-col items-end gap-1 self-end">
        <span className={`${label} text-muted`}>{message.author?.trim() ? message.author.toUpperCase() : "YOU"}</span>
        <div className="whitespace-pre-wrap break-words rounded-[12px_4px_12px_12px] bg-action-tint px-3 py-2.5">
          {message.text}
        </div>
        {chosen ? <span className="text-[13px] text-muted">→ {chosen}</span> : null}
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-1">
      <span className={`${label} text-link`}>AGENT</span>
      <div className="flex flex-col gap-2.5 whitespace-pre-wrap break-words rounded-[4px_12px_12px_12px] bg-subtle px-3 py-2.5">
        <span>{message.text}</span>
        {children}
      </div>
    </div>
  );
}

export function WorkingBubble({ text }: { text: string }) {
  return (
    <div className="flex flex-col gap-1">
      <span className={`${label} text-link`}>AGENT</span>
      <div
        role="status"
        className="flex items-center gap-2.5 rounded-[4px_12px_12px_12px] bg-info-tint px-3 py-2.5 text-info-text"
      >
        <svg
          width="16"
          height="16"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          className="shrink-0 animate-spin motion-reduce:animate-none"
          aria-hidden="true"
        >
          <path d="M8 1.5a6.5 6.5 0 1 1-6.5 6.5" />
        </svg>
        {text}
      </div>
    </div>
  );
}

export function OptionButtons({
  options,
  armedId,
  isDisabled,
  onPick,
}: {
  options: Option[];
  armedId: string | null;
  isDisabled: (id: string) => boolean;
  onPick: (o: Option) => void;
}) {
  const single = options.length === 1;
  return (
    <div className="flex flex-col gap-1.5">
      {options.map((o) => {
        const armed = o.id === armedId;
        const tone = armed
          ? "border-2 border-action bg-action-tint font-bold text-action-tint-text"
          : single
            ? "border-0 bg-action font-bold text-white enabled:hover:bg-action-tint-text"
            : o.primary
              ? "border border-action bg-surface font-bold text-action-tint-text enabled:hover:bg-action-tint"
              : "border border-border-input bg-surface font-semibold text-ink enabled:hover:bg-subtle";
        return (
          <button
            key={o.id}
            type="button"
            disabled={isDisabled(o.id)}
            aria-pressed={o.needs_text ? armed : undefined}
            onClick={() => onPick(o)}
            className={`min-h-10 rounded-control px-3.5 text-left text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-link disabled:cursor-not-allowed disabled:opacity-50 ${tone}`}
          >
            {o.label}
            {o.needs_text ? "…" : ""}
          </button>
        );
      })}
    </div>
  );
}

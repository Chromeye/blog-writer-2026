import type { KeyboardEvent, Ref } from "react";
import type { Option } from "@/api/types";

const MAX = 10_000;

export function ReplyBox({
  value,
  onChange,
  onSend,
  placeholder,
  disabled,
  sending,
  busy,
  inputRef,
  armed,
  onDisarm,
  errors,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  placeholder: string;
  /** Nothing can be sent now. */
  disabled: boolean;
  /** A reply is on its way: the box stays mounted (keeps focus) but is read-only. */
  sending: boolean;
  /** The graph is running: show the hint. */
  busy: boolean;
  inputRef: Ref<HTMLTextAreaElement>;
  armed: Option | null;
  onDisarm: () => void;
  errors: string[];
}) {
  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      onSend();
    }
  }
  return (
    <div className="flex flex-col gap-2 border-t border-border p-3">
      {armed ? (
        <div className="flex items-center gap-1 self-start rounded-full border border-action-tint-border bg-action-tint py-0.5 pr-1 pl-2.5 text-[13px] font-bold text-action-tint-text">
          {armed.label}
          <button
            type="button"
            aria-label={`Stop: ${armed.label}`}
            onClick={onDisarm}
            className="flex size-7 items-center justify-center rounded-full hover:bg-action-tint-border"
          >
            <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M3.5 3.5l9 9M12.5 3.5l-9 9" />
            </svg>
          </button>
        </div>
      ) : null}
      <div className="flex items-end gap-2">
        <textarea
          rows={2}
          aria-label="Reply"
          value={value}
          maxLength={MAX}
          ref={inputRef}
          disabled={disabled && !sending}
          readOnly={sending}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          className={`flex-1 resize-none rounded-control bg-surface px-3 py-2.5 text-[15px] text-ink disabled:border-border disabled:bg-bg ${
            armed ? "border-2 border-action" : "border border-border-input"
          }`}
        />
        <button
          type="button"
          aria-label="Send"
          disabled={disabled}
          onClick={onSend}
          className="flex size-11 shrink-0 items-center justify-center rounded-control bg-action text-white enabled:hover:bg-action-tint-text disabled:border disabled:border-border disabled:bg-subtle disabled:text-muted"
        >
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M3 9h11M10 4l5 5-5 5" />
          </svg>
        </button>
      </div>
      {value.length > 9000 ? (
        <span className="text-[13px] text-muted">
          {value.length} / {MAX}
        </span>
      ) : null}
      {busy ? (
        <span className="text-[13px] text-muted">The agent is working. You can reply when it asks.</span>
      ) : null}
      {errors.length > 0 ? (
        <div role="alert" className="flex flex-col gap-0.5 text-[13px] text-action-tint-text">
          {errors.map((m, i) => (
            <span key={i}>{m}</span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

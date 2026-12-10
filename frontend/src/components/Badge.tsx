import type { ReactNode } from "react";

export type BadgeTone = "success" | "action" | "info" | "warning" | "neutral";

const tones: Record<BadgeTone, string> = {
  success: "border-success-border bg-success-tint text-success-text",
  action: "border-action-tint-border bg-action-tint text-action-tint-text",
  info: "border-info-tint bg-info-tint text-info-text",
  warning: "border-warning-border bg-warning-tint text-warning-text",
  neutral: "border-border bg-subtle text-muted",
};

export function Badge({ tone, children }: { tone: BadgeTone; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-3 py-1 text-[13px] font-semibold ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

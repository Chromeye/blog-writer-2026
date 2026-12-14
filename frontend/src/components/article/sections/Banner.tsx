import type { ReactNode } from "react";
import { Disclosure } from "@/components/Disclosure";

const TONES = {
  warning: "border-warning-border bg-warning-tint text-warning-text",
  success: "border-success-border bg-success-tint text-success-text",
  neutral: "border-border bg-subtle text-body2",
  alert: "border-action-tint-border bg-action-tint text-action-tint-text",
} as const;

export function Banner({
  tone,
  role,
  children,
}: {
  tone: keyof typeof TONES;
  role?: "status";
  children: ReactNode;
}) {
  return (
    <div role={role} className={`rounded-panel border p-4 text-[15px] ${TONES[tone]}`}>
      {children}
    </div>
  );
}

export function Collapsed({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Disclosure title={title} className="rounded-panel border border-border bg-surface p-4" summaryClassName="font-semibold text-ink">
      <div className="mt-3">{children}</div>
    </Disclosure>
  );
}

export function TextList({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <h3 className="font-semibold text-ink">{title}</h3>
      <ul className="mt-1 list-disc space-y-0.5 pl-6 text-[15px] text-body2">
        {items.map((s, i) => (
          <li key={`${i}-${s}`}>{s}</li>
        ))}
      </ul>
    </div>
  );
}

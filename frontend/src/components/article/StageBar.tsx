import { STAGES } from "@/lib/stages";

type Props = {
  current: number;
  round: number;
  failed: boolean;
  /** Completed article: every stage is done. */
  complete?: boolean;
};

/** The six stages: done = ink bar, current = brand bar + bold label, upcoming = border grey. */
export function StageBar({ current, round, failed, complete = false }: Props) {
  return (
    <ol aria-label="Stages" className="grid grid-cols-6 gap-2">
      {STAGES.map((name, i) => {
        const n = i + 1;
        const state = complete || n < current ? "done" : n === current ? (failed ? "failed" : "current") : "upcoming";
        const bar = state === "done" ? "bg-ink" : state === "current" ? "bg-brand" : state === "failed" ? "bg-warning-border" : "bg-border";
        const label = n === 1 && round > 1 ? `${name} · round ${round}` : name;
        return (
          <li
            key={name}
            data-state={state}
            aria-current={state === "current" || state === "failed" ? "step" : undefined}
            className="min-w-0"
          >
            <div className={`h-1.5 rounded-full ${bar}`} />
            <div
              className={`mt-2 text-[13px] leading-tight ${
                state === "current" || state === "failed" ? "font-bold text-ink" : state === "done" ? "text-ink" : "text-muted"
              }`}
            >
              {label}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

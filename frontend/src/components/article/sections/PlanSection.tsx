import { Markdown } from "@/components/Markdown";
import { formatInt } from "@/lib/format";

type Props = { plan: string; draft: number; sources: number; wordTarget: number };

export function PlanSection({ plan, draft, sources, wordTarget }: Props) {
  return (
    <section className="space-y-2">
      <h2 className="font-heading text-xl font-bold text-ink">Plan</h2>
      <p className="text-[14px] text-muted">
        {`Draft ${draft} · ${sources} sources · target ${formatInt(wordTarget)} words`}
      </p>
      <Markdown>{plan}</Markdown>
    </section>
  );
}

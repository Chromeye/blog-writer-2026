import { Markdown } from "@/components/Markdown";
import { Banner, Collapsed } from "./Banner";
import { DraftSection } from "./DraftSection";

export function ValidatorEmpty({
  message,
  plan,
  draft,
  feedback,
}: {
  message: string;
  plan: string;
  draft: string;
  feedback: string;
}) {
  return (
    <div className="space-y-4">
      <Banner tone="warning">{message}</Banner>
      {plan !== "" && (
        <Collapsed title="Plan">
          <Markdown>{plan}</Markdown>
        </Collapsed>
      )}
      <DraftSection title="Last draft" draft={draft} feedback={feedback} />
    </div>
  );
}

import { Markdown } from "@/components/Markdown";
import { Banner } from "./Banner";

export function EmptyOutput({ message, plan }: { message: string; plan: string }) {
  return (
    <div className="space-y-4">
      <Banner tone="warning">{message}</Banner>
      {plan !== "" && <Markdown>{plan}</Markdown>}
    </div>
  );
}

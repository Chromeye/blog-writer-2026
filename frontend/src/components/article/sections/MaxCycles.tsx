import { Banner, TextList } from "./Banner";

export function MaxCycles({ message, questions }: { message: string; questions: string[] }) {
  return (
    <div className="space-y-4">
      <Banner tone="warning">{message}</Banner>
      <TextList title="Open questions" items={questions} />
    </div>
  );
}

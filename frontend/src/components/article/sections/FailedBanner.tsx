import { Banner } from "./Banner";

type Props = { stage: string; error: string | null; afterCompletion: boolean; lostReply: boolean };

export function FailedBanner({ stage, error, afterCompletion, lostReply }: Props) {
  return (
    <Banner tone="warning">
      <div className="font-semibold">{`Failed at ${stage}`}</div>
      {error && <p className="mt-1 whitespace-pre-wrap">{error}</p>}
      <p className="mt-2">
        {afterCompletion ? "Use Keep previous version above." : "Use Retry from last checkpoint above."}
      </p>
      {lostReply && (
        <p className="mt-1">Your last reply was not applied. Retry will ask the question again.</p>
      )}
    </Banner>
  );
}

import type { AllWalledDetails, NoRelevantDetails } from "@/api/types";
import { formatInt } from "@/lib/format";
import { safeHref } from "@/lib/url";
import { Banner, TextList } from "./Banner";

function Link({ url, text }: { url: string; text: string }) {
  const href = safeHref(url);
  return href ? (
    <a href={href} target="_blank" rel="noreferrer" className="text-link underline hover:text-link-hover">
      {text}
    </a>
  ) : (
    <span>{text}</span>
  );
}

export function SearchFailure({
  message,
  details,
}: {
  message: string;
  details: Partial<NoRelevantDetails & AllWalledDetails>;
}) {
  const best = details.best ?? [];
  const urls = details.urls ?? [];
  return (
    <div className="space-y-4">
      <Banner tone="warning">{message}</Banner>
      <TextList title="Queries used" items={details.queries ?? []} />
      {best.length > 0 && (
        <div>
          <h3 className="font-semibold text-ink">Best results</h3>
          <ul className="mt-1 space-y-0.5 text-[15px] text-body2">
            {best.map((s, i) => (
              <li key={`${i}-${s.url}`}>
                <Link url={s.url} text={s.title} /> <span className="text-muted">{s.score.toFixed(2)}</span>
              </li>
            ))}
          </ul>
          {details.total_results != null && (
            <p className="mt-1 text-[14px] text-muted">{`${formatInt(details.total_results)} results in total`}</p>
          )}
        </div>
      )}
      {urls.length > 0 && (
        <div>
          <h3 className="font-semibold text-ink">Walled or empty pages</h3>
          <ul className="mt-1 space-y-0.5 text-[15px] text-body2">
            {urls.map((u, i) => (
              <li key={`${i}-${u}`}>
                <Link url={u} text={u} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

import type { Article } from "@/api/types";
import { safeHref } from "@/lib/url";
import { badge, isBusy } from "@/lib/status";

/** Shown only while the graph is in motion. */
export function LiveProgress({ article, progress }: { article: Article; progress: string[] }) {
  if (!isBusy(article)) return null;
  const lines = progress.slice(-5);
  return (
    <div
      aria-live="polite"
      className="rounded-panel border border-info-tint bg-info-tint p-4 text-info-text"
    >
      <div className="flex items-center gap-3 font-semibold">
        <span
          aria-hidden
          className="inline-block size-4 animate-spin rounded-full border-2 border-info-text border-t-transparent"
        />
        <span>{article.progress_note || badge(article).text}</span>
      </div>
      {lines.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-[14px]">
          {lines.map((l, i) => (
            <li key={`${progress.length - lines.length + i}`}>{l}</li>
          ))}
        </ul>
      )}
      {article.status === "researching" && article.sources.length > 0 && (
        <div className="mt-3 text-[14px]">
          <div className="font-semibold">Sources found so far</div>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {article.sources.map((s, i) => {
              const href = safeHref(s.url);
              return (
                <li key={`${s.url}-${i}`}>
                  {href ? (
                    <a href={href} target="_blank" rel="noreferrer" className="text-link underline">
                      {s.title}
                    </a>
                  ) : (
                    s.title
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}

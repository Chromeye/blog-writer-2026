import type { Source } from "@/api/types";

const heading = /^#{1,6}\s+(.*?)\s*#*\s*$/;
const item = /^\s*(\d+)[.)]\s+(.*)$/;
const mdLink = /\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)/;
const bareUrl = /https?:\/\/[^\s)>\]]+/;

const norm = (url: string) => url.trim().replace(/\/+$/, "");

/** The numbered `## Sources` list of an article: `[n]` for each listed URL. */
function listedUrls(articleMd: string): Map<string, number> {
  const out = new Map<string, number>();
  let inSources = false;
  for (const line of articleMd.split("\n")) {
    const h = heading.exec(line);
    if (h) {
      inSources = h[1].trim().toLowerCase() === "sources";
      continue;
    }
    if (!inSources) continue;
    const m = item.exec(line);
    if (!m) continue;
    const url = mdLink.exec(m[2])?.[1] ?? bareUrl.exec(m[2])?.[0];
    if (url && !out.has(norm(url))) out.set(norm(url), Number(m[1]));
  }
  return out;
}

/** Maps each source URL found in the article's `## Sources` list to its `[n]`, in list order. */
export function citedSources(articleMd: string, sources: Source[]): Map<string, number> {
  const listed = listedUrls(articleMd);
  const cited = sources
    .map((s) => [s.url, listed.get(norm(s.url))] as const)
    .filter((e): e is readonly [string, number] => e[1] !== undefined)
    .sort((a, b) => a[1] - b[1]);
  return new Map(cited);
}

/** The host of a URL without a leading `www.`, or the input when it is not a URL. */
export function domainOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

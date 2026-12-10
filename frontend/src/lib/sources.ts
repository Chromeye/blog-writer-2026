import type { Source } from "@/api/types";

const heading = /^#{1,6}\s+(.*?)\s*#*\s*$/;
const item = /^\s*(\d+)[.)]\s+(.*)$/;
const bareUrl = /https?:\/\/[^\s)>\]]+/;

/** The URL of the first `[text](url)` link in a line; parentheses inside the URL must balance. */
function linkUrl(line: string): string | undefined {
  const start = line.indexOf("](");
  if (start < 0) return undefined;
  let depth = 0;
  for (let i = start + 2; i < line.length; i++) {
    const c = line[i];
    if (c === "(") depth++;
    else if (c === ")") {
      if (depth === 0) return line.slice(start + 2, i).trim().replace(/^<|>$/g, "").split(/\s+/)[0];
      depth--;
    }
  }
  return undefined;
}

/** A comparison key: scheme, host case, a leading `www.`, the fragment and trailing slashes do not count. */
function norm(url: string): string {
  try {
    const u = new URL(url.trim());
    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    return `${host}${u.port ? `:${u.port}` : ""}${u.pathname}${u.search}`.replace(/\/+$/, "");
  } catch {
    return url.trim().replace(/#.*$/, "").replace(/\/+$/, "");
  }
}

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
    const url = linkUrl(m[2]) ?? bareUrl.exec(m[2])?.[0];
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

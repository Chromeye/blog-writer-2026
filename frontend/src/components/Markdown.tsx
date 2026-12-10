import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { safeHref } from "@/lib/url";

const linkCls = "text-link underline hover:text-link-hover";

/**
 * Markdown for plans and articles. No raw HTML; links open in a new tab. Images become a link
 * with their alt text (no `<img>`: nothing is loaded from outside at runtime).
 */
export function Markdown({ children }: { children: string }) {
  return (
    <div className="markdown space-y-3 text-[16px] leading-relaxed text-body2 [&_h1]:font-heading [&_h1]:text-2xl [&_h1]:font-bold [&_h1]:text-ink [&_h2]:font-heading [&_h2]:text-xl [&_h2]:font-bold [&_h2]:text-ink [&_h3]:font-heading [&_h3]:text-lg [&_h3]:font-bold [&_h3]:text-ink [&_ol]:list-decimal [&_ol]:pl-6 [&_ul]:list-disc [&_ul]:pl-6 [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-border [&_td]:px-3 [&_td]:py-1.5 [&_th]:border [&_th]:border-border [&_th]:bg-subtle [&_th]:px-3 [&_th]:py-1.5 [&_th]:text-left [&_blockquote]:border-l-4 [&_blockquote]:border-border [&_blockquote]:pl-4 [&_code]:rounded [&_code]:bg-subtle [&_code]:px-1">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children: kids }) => (
            <a href={href} target="_blank" rel="noreferrer" className={linkCls}>
              {kids}
            </a>
          ),
          img: ({ src, alt }) => {
            const href = typeof src === "string" ? safeHref(src) : undefined;
            const text = alt || "Image";
            return href ? (
              <a href={href} target="_blank" rel="noreferrer" className={linkCls}>
                {text}
              </a>
            ) : (
              <span>{text}</span>
            );
          },
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}

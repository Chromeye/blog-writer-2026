import type { ReactNode } from "react";

/**
 * A <details> block whose summary has a chevron on the right: down when closed, up when open.
 * The browser's own marker is hidden so every collapsible looks the same.
 */
export function Disclosure({
  title,
  defaultOpen = false,
  className,
  summaryClassName,
  children,
}: {
  title: ReactNode;
  defaultOpen?: boolean;
  className: string;
  summaryClassName: string;
  children: ReactNode;
}) {
  return (
    <details open={defaultOpen} className={`group ${className}`}>
      <summary
        className={`flex cursor-pointer list-none items-center justify-between gap-3 [&::-webkit-details-marker]:hidden ${summaryClassName}`}
      >
        <span>{title}</span>
        <svg
          aria-hidden="true"
          data-chevron
          width="16"
          height="16"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          className="shrink-0 text-muted transition-transform group-open:rotate-180"
        >
          <path d="M4 6l4 4 4-4" />
        </svg>
      </summary>
      {children}
    </details>
  );
}

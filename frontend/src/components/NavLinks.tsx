"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  {
    href: "/",
    label: "Articles",
    // The list and every article screen, but not the new-article screen.
    isActive: (p: string) => p === "/" || (p.startsWith("/articles/") && p !== "/articles/new"),
  },
  {
    href: "/settings",
    label: "Settings",
    isActive: (p: string) => p === "/settings" || p.startsWith("/settings/"),
  },
];

export function NavLinks() {
  const pathname = usePathname();
  return (
    <>
      {links.map(({ href, label, isActive }) => {
        const active = isActive(pathname);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`flex min-h-11 items-center rounded-control px-3 text-[15px] font-semibold ${
              active
                ? "bg-action-tint text-action-tint-text"
                : "text-body2 hover:bg-subtle"
            }`}
          >
            {label}
          </Link>
        );
      })}
    </>
  );
}

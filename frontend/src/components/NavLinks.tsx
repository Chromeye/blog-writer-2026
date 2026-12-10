"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  { href: "/", label: "Articles" },
  { href: "/settings", label: "Settings" },
];

export function NavLinks() {
  const pathname = usePathname();
  return (
    <>
      {links.map(({ href, label }) => {
        const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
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

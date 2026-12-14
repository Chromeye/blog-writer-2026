import Link from "next/link";
import type { ReactNode } from "react";
import { BudgetBanner } from "./BudgetBanner";
import { NavLinks } from "./NavLinks";
import { Wordmark } from "./Wordmark";

export function Shell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-wrap">
      <nav
        aria-label="Main"
        className="flex w-full flex-col gap-4 border-r border-border bg-surface p-5 md:w-60 md:shrink-0"
      >
        <Link href="/" className="block pb-2">
          <Wordmark /> <span className="block pt-1 text-[13px] font-semibold uppercase tracking-[0.12em] text-muted">Blog Agent</span>
        </Link>
        <Link
          href="/articles/new"
          className="flex min-h-11 items-center justify-center rounded-control bg-action px-4 text-[15px] font-semibold text-white hover:bg-action-tint-text"
        >
          Start Article
        </Link>
        <button
          type="button"
          disabled
          className="flex min-h-11 cursor-not-allowed items-center justify-between rounded-control border border-dashed border-decor px-4 text-[15px] font-semibold text-muted"
        >
          Start Research
          <span className="rounded-full bg-subtle-2 px-2 py-0.5 text-[11px] font-bold text-muted">
            PHASE 2
          </span>
        </button>
        <div className="flex flex-col gap-1">
          <NavLinks />
        </div>
        <p className="mt-auto pt-6 text-[13px] text-muted">
          Internal tool · a Chromeye X experiment
        </p>
      </nav>
      <main className="min-w-0 flex-1 p-8 md:p-12">
        <BudgetBanner />
        {children}
      </main>
    </div>
  );
}

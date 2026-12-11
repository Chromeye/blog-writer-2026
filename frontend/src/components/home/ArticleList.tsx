"use client";

import { useEffect, useState } from "react";
import { useArticles } from "@/api/queries";
import type { Sort } from "@/api/types";
import { ArticleRow } from "./ArticleRow";
import { ListControls } from "./ListControls";

export function ArticleList() {
  const [filter, setFilter] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<Sort>("date_desc");

  useEffect(() => {
    const t = setTimeout(() => setQ(filter.trim()), 300);
    return () => clearTimeout(t);
  }, [filter]);

  const { data, error } = useArticles(q, sort);

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-heading text-4xl font-bold tracking-tight">Articles.</h1>
          <p className="mt-1 text-[15px] text-muted">One shared pool. Everyone sees every article.</p>
        </div>
        {data && (
          <div className="flex gap-2">
            <span className="rounded-full border border-border bg-surface px-3 py-1.5 text-sm">
              <b>{data.counters.total}</b> total
            </span>
            <span className="rounded-full border border-action-tint-border bg-action-tint px-3 py-1.5 text-sm text-action-tint-text">
              <b>{data.counters.in_progress}</b> in progress
            </span>
          </div>
        )}
      </div>
      <ListControls filter={filter} onFilter={setFilter} sort={sort} onSort={setSort} />
      {error && <p role="alert" className="text-sm text-action-tint-text">{error.message}</p>}
      {!data && !error && <p className="text-muted">Loading articles…</p>}
      {data && data.items.length === 0 && (
        <p className="text-muted">No articles yet. Start one with Start Article.</p>
      )}
      {data && data.items.length > 0 && (
        <ul className="flex flex-col gap-2">
          {data.items.map((a) => (
            <ArticleRow key={a.id} article={a} />
          ))}
        </ul>
      )}
    </>
  );
}

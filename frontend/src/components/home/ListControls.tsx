"use client";

import type { Sort } from "@/api/types";

const SORTS: { value: Sort; label: string }[] = [
  { value: "date_desc", label: "Latest first" },
  { value: "date_asc", label: "Oldest first" },
  { value: "title_asc", label: "Title A–Z" },
  { value: "title_desc", label: "Title Z–A" },
];

const field =
  "min-h-11 rounded-control border border-border-input bg-surface px-3.5 text-[15px] font-normal text-ink";

type Props = {
  filter: string;
  onFilter: (v: string) => void;
  sort: Sort;
  onSort: (v: Sort) => void;
};

export function ListControls({ filter, onFilter, sort, onSort }: Props) {
  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="flex flex-[1_1_280px] flex-col gap-1.5 text-[13px] font-semibold text-muted">
        Filter
        <input
          type="search"
          className={field}
          placeholder="Title, author or company"
          value={filter}
          onChange={(e) => onFilter(e.target.value)}
        />
      </label>
      <label className="flex flex-[0_1_220px] flex-col gap-1.5 text-[13px] font-semibold text-muted">
        Sort
        <select className={field} value={sort} onChange={(e) => onSort(e.target.value as Sort)}>
          {SORTS.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

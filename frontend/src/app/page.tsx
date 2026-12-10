import { ArticleList } from "@/components/home/ArticleList";

export default function HomePage() {
  return (
    <div className="flex flex-col gap-6">
      <div
        aria-hidden="true"
        className="flex h-40 items-center justify-center rounded-xl border-[1.5px] border-dashed border-decor bg-subtle-2 text-sm font-semibold text-muted"
      >
        [IMAGE: header banner, ~1100×160]
      </div>
      <ArticleList />
    </div>
  );
}

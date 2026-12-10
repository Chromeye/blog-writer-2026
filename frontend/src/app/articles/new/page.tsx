import { ArticleForm } from "@/components/article/ArticleForm";

export default function NewArticlePage() {
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
      <section
        aria-label="Progress"
        className="flex min-h-64 items-center justify-center rounded-xl border border-border bg-surface p-6 text-center text-[15px] text-muted"
      >
        Start an article to see research progress here.
      </section>
      <aside aria-label="New article" className="flex flex-col gap-6">
        <ArticleForm mode="new" />
      </aside>
    </div>
  );
}

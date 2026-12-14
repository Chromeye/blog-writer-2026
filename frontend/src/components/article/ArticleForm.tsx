"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { Article } from "@/api/types";
import { ApiError } from "@/api/client";
import { useCompanies, useCreateArticle, useSettings } from "@/api/queries";
import { Button } from "@/components/Button";
import { useBudgetBlocked } from "@/hooks/useBudgetBlocked";
import { useStoredAuthor } from "@/hooks/useStoredAuthor";
import { BLOCKED_NOTE } from "@/lib/budget";
import { setAuthor } from "@/lib/author";
import { companyLabel } from "@/lib/format";

type Props = { mode: "new" } | { mode: "readonly"; article: Article };

const field =
  "min-h-11 rounded-control border border-border-input bg-surface px-3.5 text-[15px] font-normal text-ink";
const label = "flex flex-col gap-1.5 text-[13px] font-semibold text-muted";

export function ArticleForm(props: Props) {
  if (props.mode === "readonly") return <ReadonlyFields article={props.article} />;
  return <NewForm />;
}

function ReadonlyFields({ article }: { article: Article }) {
  const rows: [string, string][] = [
    ["Article title / topic", article.topic],
    ["Company", companyLabel(article.company)],
    ["Author", article.author],
  ];
  return (
    <dl className="flex flex-col gap-3">
      {rows.map(([k, v]) => (
        <div key={k} className="flex flex-col gap-1">
          <dt className="text-[13px] font-semibold text-muted">{k}</dt>
          <dd className="text-[15px] text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function NewForm() {
  const router = useRouter();
  const companies = useCompanies();
  const create = useCreateArticle();
  const [topic, setTopic] = useState("");
  const [chosen, setChosen] = useState("");
  const stored = useStoredAuthor();
  const [typed, setTyped] = useState<string | null>(null);
  const author = typed ?? stored;

  const options = companies.data ?? [];
  const company = chosen || options[0] || "";
  const settings = useSettings().data;
  const blocked = useBudgetBlocked(settings ? [settings.thinking_model, settings.fast_model] : []);
  const canSubmit =
    topic.trim() !== "" && company !== "" && !create.isPending && !create.isSuccess && !blocked;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!canSubmit) return;
    create.mutate(
      { topic: topic.trim(), company, author: author.trim() },
      {
        onSuccess: (a) => {
          setAuthor(author.trim());
          router.push(`/articles/${a.id}`);
        },
      },
    );
  }

  const messagesOf = (e: unknown) => (e instanceof ApiError ? e.messages : e ? ["Something went wrong"] : []);
  const messages = [...messagesOf(companies.error), ...messagesOf(create.error)];
  const noCompanies = companies.isSuccess && options.length === 0;

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className={label}>
        Article title / topic
        <input
          className={field}
          required
          maxLength={500}
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
        />
      </label>
      <label className={label}>
        Company
        <select className={field} value={company} onChange={(e) => setChosen(e.target.value)}>
          {companies.isPending && (
            <option value="" disabled>
              Loading…
            </option>
          )}
          {options.map((c) => (
            <option key={c} value={c}>
              {companyLabel(c)}
            </option>
          ))}
        </select>
      </label>
      <label className={label}>
        Author
        <input
          className={field}
          maxLength={100}
          value={author}
          onChange={(e) => {
            setTyped(e.target.value);
          }}
        />
      </label>
      {noCompanies && <p className="text-sm text-muted">No companies configured.</p>}
      <Button type="submit" variant="primary" disabled={!canSubmit}>
        Start article
      </Button>
      {blocked && <p className="text-sm text-action-tint-text">{BLOCKED_NOTE}</p>}
      {messages.length > 0 && (
        <div role="alert" className="flex flex-col gap-1 text-sm text-action-tint-text">
          {messages.map((m, i) => (
            <p key={i}>{m}</p>
          ))}
        </div>
      )}
    </form>
  );
}

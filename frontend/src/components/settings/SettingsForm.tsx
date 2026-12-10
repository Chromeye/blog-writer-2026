"use client";

import { useState, type FormEvent } from "react";
import { ApiError } from "@/api/client";
import { useModels, useResetSettings, useSaveSettings, useSettings } from "@/api/queries";
import type { AppSettings, ModelInfo } from "@/api/types";
import { Button } from "@/components/Button";
import { ConfirmButton } from "@/components/ConfirmButton";

type NumKey =
  | "word_target"
  | "doc_relevance_cutoff"
  | "max_cycles"
  | "max_feedback_cycles"
  | "max_results"
  | "max_doc_chars";

const NUMBERS: { key: NumKey; label: string; hint?: string; min: number; max: number; step: number }[] = [
  { key: "word_target", label: "Article word target", min: 300, max: 6000, step: 100 },
  {
    key: "doc_relevance_cutoff",
    label: "Relevance cutoff",
    hint: "Search results below this score are dropped",
    min: 0.1,
    max: 0.95,
    step: 0.05,
  },
  { key: "max_cycles", label: "Max research rounds", hint: "Before asking you what to do", min: 1, max: 6, step: 1 },
  {
    key: "max_feedback_cycles",
    label: "Max validator feedback cycles",
    hint: "Then the article is marked completed",
    min: 0,
    max: 5,
    step: 1,
  },
  { key: "max_results", label: "Search results per query", min: 1, max: 10, step: 1 },
  {
    key: "max_doc_chars",
    label: "Max characters per source",
    hint: "Longer sources are cut",
    min: 2000,
    max: 50000,
    step: 1000,
  },
];

const field =
  "min-h-11 rounded-control border border-border-input bg-surface px-3.5 text-[15px] font-normal text-ink";
const label = "flex flex-col gap-1.5 text-sm font-semibold text-ink";
const hintCls = "text-[13px] font-normal text-muted";
const card = "flex flex-col gap-4 rounded-xl border border-border bg-surface px-7 py-6";
const h2 = "font-heading text-xl font-bold";

export function SettingsForm() {
  const settings = useSettings();
  const models = useModels();
  if (settings.data && models.data) return <Form initial={settings.data} models={models.data} />;
  const err = settings.error ?? models.error;
  if (err) {
    return (
      <p role="alert" className="text-sm text-action-tint-text">
        {err instanceof ApiError ? err.messages.join(" ") : "Something went wrong"}
      </p>
    );
  }
  return <p className="text-[15px] text-muted">Loading…</p>;
}

function modelOptions(models: ModelInfo[], slot: "thinking" | "fast") {
  return models.filter((m) => m.use_for.includes(slot));
}

function Form({ initial, models }: { initial: AppSettings; models: ModelInfo[] }) {
  // Initialised once: a refetch or a failed save must not overwrite what the user typed.
  const [thinking, setThinking] = useState(initial.thinking_model);
  const [fast, setFast] = useState(initial.fast_model);
  const [nums, setNums] = useState<Record<NumKey, string>>(
    () => Object.fromEntries(NUMBERS.map((n) => [n.key, String(initial[n.key])])) as Record<NumKey, string>,
  );
  const save = useSaveSettings();
  const reset = useResetSettings();
  const [saved, setSaved] = useState(false);

  const byId = new Map(models.map((m) => [m.id, m]));
  const tm = byId.get(thinking);
  const fm = byId.get(fast);
  const busy = save.isPending || reset.isPending;

  function submit(e: FormEvent) {
    e.preventDefault();
    setSaved(false);
    reset.reset();
    const body: AppSettings = {
      thinking_model: thinking,
      fast_model: fast,
      ...(Object.fromEntries(NUMBERS.map((n) => [n.key, Number(nums[n.key])])) as Record<NumKey, number>),
    };
    save.mutate(body, { onSuccess: () => setSaved(true) });
  }

  function doReset() {
    setSaved(false);
    save.reset();
    reset.mutate(undefined, {
      onSuccess: (s) => {
        setThinking(s.thinking_model);
        setFast(s.fast_model);
        setNums(Object.fromEntries(NUMBERS.map((n) => [n.key, String(s[n.key])])) as Record<NumKey, string>);
      },
    });
  }

  const err = save.error ?? reset.error;
  const messages = err instanceof ApiError ? err.messages : err ? ["Something went wrong"] : [];

  const numberField = (k: NumKey) => {
    const n = NUMBERS.find((x) => x.key === k)!;
    return (
      <label key={k} className={label}>
        {n.label}
        {n.hint && <span className={hintCls}>{n.hint}</span>}
        <input
          type="number"
          className={`${field} w-36`}
          min={n.min}
          max={n.max}
          step={n.step}
          required
          value={nums[k]}
          onChange={(e) => {
            setSaved(false);
            setNums({ ...nums, [k]: e.target.value });
          }}
        />
      </label>
    );
  };

  const modelSelect = (
    text: string,
    slot: "thinking" | "fast",
    value: string,
    set: (v: string) => void,
    chosen: ModelInfo | undefined,
  ) => (
    <label className={label}>
      {text}
      <select
        className={field}
        value={value}
        onChange={(e) => {
          setSaved(false);
          set(e.target.value);
        }}
      >
        {!chosen && <option value={value}>{value}</option>}
        {modelOptions(models, slot).map((m) => (
          <option key={m.id} value={m.id}>
            {m.label}
            {m.local ? "" : " · cloud"}
          </option>
        ))}
      </select>
      {chosen && !chosen.local && (
        <span className={hintCls}>Sends sources and drafts to the provider.</span>
      )}
    </label>
  );

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <section className={card}>
        <h2 className={h2}>Models</h2>
        {modelSelect("Thinking model (planning, writing, validating)", "thinking", thinking, setThinking, tm)}
        {modelSelect("Fast model (queries, selection, routing)", "fast", fast, setFast, fm)}
        {tm?.local && fm?.local && tm.id !== fm.id && (
          <p className={hintCls}>Two different local models may cause model reloads on the GPU.</p>
        )}
      </section>
      <section className={card}>
        <h2 className={h2}>Article and research</h2>
        <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">{NUMBERS.map((n) => numberField(n.key))}</div>
      </section>
      {messages.length > 0 && (
        <div role="alert" className="flex flex-col gap-1 text-sm text-action-tint-text">
          {messages.map((m, i) => (
            <p key={i}>{m}</p>
          ))}
        </div>
      )}
      {saved && (
        <p role="status" className="text-sm font-semibold text-ink">
          Saved.
        </p>
      )}
      <div className="flex gap-2.5">
        <Button type="submit" variant="primary" disabled={busy}>
          Save
        </Button>
        <ConfirmButton
          label="Reset to defaults"
          confirmText="Reset all settings to their defaults for everyone?"
          confirmLabel="Reset"
          disabled={busy}
          onConfirm={doReset}
        />
      </div>
    </form>
  );
}

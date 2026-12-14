"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { api, ApiError, call } from "@/api/client";
import { isOlder } from "@/lib/stream";
import type {
  AppSettings,
  Article,
  ArticleDetail,
  ArticleList,
  BudgetReport,
  Sort,
  StepUsage,
} from "@/api/types";

const keys = {
  articles: (q: string, sort: Sort) => ["articles", q, sort] as const,
  article: (id: string) => ["article", id] as const,
  settings: ["settings"] as const,
  models: ["models"] as const,
  companies: ["companies"] as const,
  usage: (month: string | undefined) => ["usage", month] as const,
  articleUsage: (id: string) => ["usage", "article", id] as const,
  budget: ["budget"] as const,
};

export function useArticles(q: string, sort: Sort) {
  return useQuery({
    queryKey: keys.articles(q, sort),
    queryFn: () =>
      call<ArticleList>(api.GET("/api/articles", { params: { query: { q: q || undefined, sort } } })),
    refetchInterval: 5000,
    placeholderData: keepPreviousData,
  });
}

export function useArticle(id: string) {
  return useQuery({
    queryKey: keys.article(id),
    queryFn: () =>
      call<ArticleDetail>(api.GET("/api/articles/{article_id}", { params: { path: { article_id: id } } })),
    // A 404 is not transient: show the deleted notice at once.
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 1,
  });
}

export function useCompanies() {
  return useQuery({
    queryKey: keys.companies,
    queryFn: () => call<string[]>(api.GET("/api/companies")),
  });
}

export function useModels(enabled = true) {
  return useQuery({
    enabled,
    queryKey: keys.models,
    queryFn: () => call(api.GET("/api/models")),
  });
}

export function useSettings() {
  return useQuery({
    queryKey: keys.settings,
    queryFn: () => call<AppSettings>(api.GET("/api/settings")),
  });
}

export function useUsage(month: string | undefined, enabled = true) {
  return useQuery({
    enabled,
    queryKey: keys.usage(month),
    queryFn: () => call(api.GET("/api/usage", { params: { query: { month } } })),
  });
}

/** This month's spend against the cap. Refetched after every article call (see `writeArticle`). */
export function useBudget(enabled = true) {
  return useQuery({
    enabled,
    queryKey: keys.budget,
    queryFn: () => call<BudgetReport>(api.GET("/api/budget")),
    refetchInterval: 15000,
  });
}

/**
 * Spend per step and model for one article. `stamp` is the article's running totals
 * (cost and tokens): when an `article` event changes them, the key changes and the rows refetch.
 */
export function useArticleUsage(id: string, stamp: string) {
  return useQuery({
    queryKey: [...keys.articleUsage(id), stamp],
    queryFn: () =>
      call<StepUsage[]>(api.GET("/api/articles/{article_id}/usage", { params: { path: { article_id: id } } })),
    placeholderData: keepPreviousData,
  });
}

/** The `stamp` for `useArticleUsage`: changes whenever a model call is recorded. */
export function usageStamp(a: Article): string {
  return `${a.cost_usd}:${a.input_tokens}:${a.output_tokens}`;
}

/**
 * Put the returned article into the cached detail (keeping its messages) and refresh the list.
 * An article older than the cached one (the stream already moved past it) is not written back.
 * With no cached detail, none is created (it would show an empty chat): the detail is refetched
 * when next needed. Returns the list refetch so a mutation settles only once the list shows the new state.
 */
export function writeArticle(qc: QueryClient, a: Article): Promise<void> {
  const key = keys.article(a.id);
  const old = qc.getQueryData<ArticleDetail>(key);
  if (old) {
    if (!isOlder(a, old.article)) qc.setQueryData<ArticleDetail>(key, { ...old, article: a });
  } else {
    void qc.invalidateQueries({ queryKey: key });
  }
  void qc.invalidateQueries({ queryKey: keys.budget });
  return qc.invalidateQueries({ queryKey: ["articles"] });
}

function useArticleMutation<V = void>(id: string, run: (v: V) => Promise<Article>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (a) => writeArticle(qc, a),
    onError: (e) => {
      if (e instanceof ApiError && e.status === 409) {
        void qc.invalidateQueries({ queryKey: keys.article(id) });
        void qc.invalidateQueries({ queryKey: ["articles"] });
      }
    },
  });
}

const path = (id: string) => ({ params: { path: { article_id: id } } });

export function useCreateArticle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { topic: string; company: string; author: string }) =>
      call<Article>(api.POST("/api/articles", { body })),
    onSuccess: (a) => writeArticle(qc, a),
  });
}

export function useReply(id: string) {
  return useArticleMutation(id, (body: { option?: string; text?: string; author?: string }) =>
    call<Article>(api.POST("/api/articles/{article_id}/reply", { ...path(id), body })),
  );
}

export function useRetry(id: string) {
  return useArticleMutation(id, () =>
    call<Article>(api.POST("/api/articles/{article_id}/retry", path(id))),
  );
}

export function useRevert(id: string) {
  return useArticleMutation(id, () =>
    call<Article>(api.POST("/api/articles/{article_id}/revert", path(id))),
  );
}

export function useCancel(id: string) {
  return useArticleMutation(id, () =>
    call<Article>(api.POST("/api/articles/{article_id}/cancel", path(id))),
  );
}

export function useDelete(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => call<unknown>(api.DELETE("/api/articles/{article_id}", path(id))),
    onSuccess: () => {
      qc.removeQueries({ queryKey: keys.article(id) });
      return qc.invalidateQueries({ queryKey: ["articles"] });
    },
    onError: (e) => {
      if (e instanceof ApiError && e.status === 409) {
        void qc.invalidateQueries({ queryKey: keys.article(id) });
        void qc.invalidateQueries({ queryKey: ["articles"] });
      }
    },
  });
}

export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: AppSettings) => call<AppSettings>(api.PUT("/api/settings", { body })),
    onSuccess: (s) => qc.setQueryData(keys.settings, s),
  });
}

export function useResetSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => call<AppSettings>(api.POST("/api/settings/reset")),
    onSuccess: (s) => qc.setQueryData(keys.settings, s),
  });
}

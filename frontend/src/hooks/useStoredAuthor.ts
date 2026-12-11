"use client";

import { useSyncExternalStore } from "react";
import { getAuthor } from "@/lib/author";

const subscribeNever = () => () => {};

/** The stored author name. The server snapshot is "" so hydration matches; the stored name follows. */
export function useStoredAuthor(): string {
  return useSyncExternalStore(subscribeNever, getAuthor, () => "");
}

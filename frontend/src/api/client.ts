import createClient from "openapi-fetch";
import type { paths } from "@/api/schema";

const base = () => process.env.NEXT_PUBLIC_API_BASE ?? "";

export const api = createClient<paths>({
  baseUrl: base(),
  // Looked up per call so tests can stub `fetch`.
  fetch: (request) => globalThis.fetch(request),
});

export class ApiError extends Error {
  status: number;
  messages: string[];
  constructor(status: number, messages: string[]) {
    super(messages.join("\n"));
    this.name = "ApiError";
    this.status = status;
    this.messages = messages;
  }
}

function messagesOf(status: number, error: unknown): string[] {
  const detail = (error as { detail?: unknown } | null | undefined)?.detail;
  if (typeof detail === "string" && detail) return [detail];
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => (d as { msg?: unknown } | null)?.msg)
      .filter((m): m is string => typeof m === "string" && m !== "");
    if (msgs.length) return msgs;
  }
  return [`Server error (${status})`];
}

/** Unwrap an openapi-fetch result: the data, or an ApiError. */
export async function call<T>(
  p: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result;
  try {
    result = await p;
  } catch {
    throw new ApiError(0, ["Can't reach the API"]);
  }
  const { data, error, response } = result;
  if (error !== undefined || !response.ok) {
    throw new ApiError(response.status, messagesOf(response.status, error));
  }
  return data as T;
}

/** Absolute URL for things that bypass the client (EventSource, the .md link). */
export function apiUrl(path: string): string {
  return `${base()}${path}`;
}

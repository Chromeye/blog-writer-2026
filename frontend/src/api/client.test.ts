import { afterEach, describe, expect, expectTypeOf, it, vi } from "vitest";
import { ApiError, api, apiUrl, call } from "@/api/client";
import { detailsOf, pendingQuestion } from "@/api/types";
import type { Article } from "@/api/types";

function respond(status: number, body: string, contentType = "application/json") {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(body, { status, headers: { "content-type": contentType } })),
  );
}

async function failure(): Promise<ApiError> {
  try {
    await call(api.GET("/api/settings"));
  } catch (e) {
    return e as ApiError;
  }
  throw new Error("call did not throw");
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("call", () => {
  it("returns data on success", async () => {
    respond(200, JSON.stringify({ total: 1 }));
    const data = await call(api.GET("/api/settings"));
    expect(data).toEqual({ total: 1 });
  });

  it("turns a 422 into one message per detail entry", async () => {
    respond(
      422,
      JSON.stringify({
        detail: [{ loc: ["body", "company"], msg: "Unknown company", type: "value_error" }],
      }),
    );
    const e = await failure();
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(422);
    expect(e.messages).toEqual(["Unknown company"]);
  });

  it("uses the string detail of a 409", async () => {
    respond(409, JSON.stringify({ detail: "Not waiting for a reply" }));
    const e = await failure();
    expect(e.status).toBe(409);
    expect(e.messages).toEqual(["Not waiting for a reply"]);
  });

  it("falls back to a generic message for a non-JSON 500", async () => {
    respond(500, "<html>boom</html>", "text/html");
    const e = await failure();
    expect(e.status).toBe(500);
    expect(e.messages).toEqual(["Server error (500)"]);
  });

  it("reports a network failure as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    const e = await failure();
    expect(e.status).toBe(0);
    expect(e.messages).toEqual(["Can't reach the API"]);
  });
});

describe("pendingQuestion", () => {
  it("is null without a question and the object with one", () => {
    const q = {
      kind: "no_queries" as const,
      stage: 1,
      message: "?",
      options: [],
      details: {},
    };
    expect(pendingQuestion({ pending_interrupt: null } as unknown as Article)).toBeNull();
    expect(pendingQuestion({ pending_interrupt: q } as unknown as Article)).toBe(q);
  });
});

describe("apiUrl", () => {
  it("prefixes NEXT_PUBLIC_API_BASE", () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE", "http://api.test");
    expect(apiUrl("/api/articles/x/events")).toBe("http://api.test/api/articles/x/events");
  });

  it("is the bare path when the base is empty", () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE", "");
    expect(apiUrl("/api/x")).toBe("/api/x");
  });
});

describe("question narrowing", () => {
  const plan = {
    kind: "plan_approval" as const,
    stage: 2,
    message: "Approve?",
    options: [],
    details: { plan: "P", draft: 1, sources: 3, word_target: 2000 },
  };
  const article = { pending_interrupt: plan } as unknown as Article;

  it("narrows details by kind without casts", () => {
    const q = pendingQuestion(article);
    if (q?.kind === "plan_approval") {
      expectTypeOf(q.details.plan).toBeString();
      expect(q.details.plan).toBe("P");
    } else {
      throw new Error("expected plan_approval");
    }
  });

  it("detailsOf returns the kind's details type", () => {
    const q = pendingQuestion(article);
    if (q?.kind !== "plan_approval") throw new Error("expected plan_approval");
    const d = detailsOf(q);
    expectTypeOf(d.word_target).toBeNumber();
    expect(d.sources).toBe(3);
  });
});

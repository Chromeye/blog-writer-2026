import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useArticleInFlight } from "./useArticleInFlight";

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("useArticleInFlight", () => {
  it("is true while pending and false after resolve", async () => {
    const { result } = renderHook(() => useArticleInFlight("a1"));
    expect(result.current.inFlight).toBe(false);
    const d = deferred<number>();
    let out!: Promise<number>;
    act(() => {
      out = result.current.run(d.promise);
    });
    expect(result.current.inFlight).toBe(true);
    await act(async () => {
      d.resolve(7);
      await out;
    });
    expect(result.current.inFlight).toBe(false);
    await expect(out).resolves.toBe(7);
  });

  it("is false after reject, and rethrows", async () => {
    const { result } = renderHook(() => useArticleInFlight("a1"));
    const d = deferred<number>();
    let out!: Promise<number>;
    act(() => {
      out = result.current.run(d.promise);
    });
    expect(result.current.inFlight).toBe(true);
    const caught = out.catch((e: unknown) => e);
    await act(async () => {
      d.reject(new Error("boom"));
      await caught;
    });
    expect(result.current.inFlight).toBe(false);
    expect(await caught).toEqual(new Error("boom"));
  });

  it("stays true until every pending promise settles", async () => {
    const { result } = renderHook(() => useArticleInFlight("a1"));
    const a = deferred<void>();
    const b = deferred<void>();
    let pa!: Promise<void>;
    let pb!: Promise<void>;
    act(() => {
      pa = result.current.run(a.promise);
      pb = result.current.run(b.promise);
    });
    await act(async () => {
      a.resolve();
      await pa;
    });
    expect(result.current.inFlight).toBe(true);
    await act(async () => {
      b.resolve();
      await pb;
    });
    expect(result.current.inFlight).toBe(false);
  });
});

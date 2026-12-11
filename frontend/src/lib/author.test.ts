import { afterEach, describe, expect, it, vi } from "vitest";
import { getAuthor, setAuthor } from "./author";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("author", () => {
  it("round-trips through localStorage", () => {
    expect(getAuthor()).toBe("");
    setAuthor("Nick");
    expect(getAuthor()).toBe("Nick");
    expect(localStorage.getItem("blogAgent.author")).toBe("Nick");
  });

  it("returns an empty string when reading throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(getAuthor()).toBe("");
  });

  it("does not throw when writing fails", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(() => setAuthor("Nick")).not.toThrow();
  });
});

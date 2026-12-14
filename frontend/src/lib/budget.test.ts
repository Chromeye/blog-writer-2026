import { describe, expect, it } from "vitest";
import { testModels } from "@/test/meta";
import { budgetOf } from "@/test/budget";
import { budgetBlocks, isPaid } from "./budget";

describe("isPaid", () => {
  it("is true only when a known model is not local", () => {
    expect(isPaid(testModels, ["fast"])).toBe(false);
    expect(isPaid(testModels, ["thinking", "fast"])).toBe(true);
    expect(isPaid(testModels, ["gone"])).toBe(false);
  });

  it("is false while the models are loading", () => {
    expect(isPaid(undefined, ["thinking"])).toBe(false);
  });
});

describe("budgetBlocks", () => {
  it("blocks paid models only when the cap is reached", () => {
    expect(budgetBlocks(budgetOf("reached", 50), testModels, ["thinking", "fast"])).toBe(true);
    expect(budgetBlocks(budgetOf("warning"), testModels, ["thinking", "fast"])).toBe(false);
    expect(budgetBlocks(budgetOf("reached", 50), testModels, ["fast", "fast"])).toBe(false);
    expect(budgetBlocks(undefined, testModels, ["thinking"])).toBe(false);
  });
});

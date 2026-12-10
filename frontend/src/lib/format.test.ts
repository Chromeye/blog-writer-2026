import { describe, expect, it } from "vitest";
import { companyLabel, formatCost, formatDate, formatDuration, formatInt } from "./format";

describe("format", () => {
  it("formatInt groups with a no-break space", () => {
    expect(formatInt(2000)).toBe("2 000");
    expect(formatInt(12)).toBe("12");
    expect(formatInt(1234567)).toBe("1 234 567");
  });
  it("formatCost", () => {
    expect(formatCost(0.004)).toBe("<$0.01");
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(0.123)).toBe("$0.12");
    expect(formatCost(12)).toBe("$12.00");
  });
  it("formatDate is DD.MM.YYYY HH:mm in local time", () => {
    const iso = "2026-12-10T09:05:00Z";
    const d = new Date(iso);
    const p = (n: number) => String(n).padStart(2, "0");
    const expected = `${p(d.getDate())}.${p(d.getMonth() + 1)}.${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
    expect(formatDate(iso)).toBe(expected);
  });
  it("companyLabel capitalises", () => {
    expect(companyLabel("streameye")).toBe("Streameye");
    expect(companyLabel("chromeye")).toBe("Chromeye");
    expect(companyLabel("")).toBe("");
  });
});

describe("formatDuration", () => {
  it("shows minutes, and hours with minutes from 60 min", () => {
    expect(formatDuration("2026-12-10T09:00:00Z", "2026-12-10T09:00:20Z")).toBe("<1 min");
    expect(formatDuration("2026-12-10T09:00:00Z", "2026-12-10T09:14:40Z")).toBe("15 min");
    expect(formatDuration("2026-12-10T09:00:00Z", "2026-12-10T11:05:00Z")).toBe("2 h 5 min");
  });
});

import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

let pathname = "/settings";
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));
vi.mock("./BudgetBanner", () => ({ BudgetBanner: () => null }));

import { Shell } from "./Shell";

const current = (name: string) =>
  screen.getByRole("link", { name }).getAttribute("aria-current") === "page";

describe("Shell", () => {
  it("renders the wordmark and product name", () => {
    render(<Shell>content</Shell>);
    expect(screen.getByText("Chromeye")).toBeInTheDocument();
    expect(screen.getByText("X")).toBeInTheDocument();
    expect(screen.getByText("Blog Agent")).toBeInTheDocument();
  });

  it("links Start Article to the new-article screen", () => {
    render(<Shell>content</Shell>);
    expect(screen.getByRole("link", { name: "Start Article" })).toHaveAttribute(
      "href",
      "/articles/new",
    );
  });

  it("shows Start Research as a disabled Phase 2 button", () => {
    render(<Shell>content</Shell>);
    const btn = screen.getByRole("button", { name: /Start Research/ });
    expect(btn).toBeDisabled();
    expect(btn).toHaveTextContent("PHASE 2");
  });

  it("marks the current page in the nav", () => {
    render(<Shell>content</Shell>);
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "Articles" })).not.toHaveAttribute(
      "aria-current",
    );
  });

  it.each([
    ["/", true, false],
    ["/articles/abc", true, false],
    ["/articles/abc/view", true, false],
    ["/articles/new", false, false],
    ["/settings", false, true],
    ["/settings/models", false, true],
    ["/settingsX", false, false],
  ])("nav highlight on %s", (path, articles, settings) => {
    pathname = path;
    render(<Shell>content</Shell>);
    expect(current("Articles")).toBe(articles);
    expect(current("Settings")).toBe(settings);
    pathname = "/settings";
  });
});

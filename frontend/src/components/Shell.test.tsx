import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/settings" }));

import { Shell } from "./Shell";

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
});

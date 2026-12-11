import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Markdown } from "./Markdown";

describe("Markdown", () => {
  it("renders a GFM table", () => {
    render(<Markdown>{"| a | b |\n|---|---|\n| 1 | 2 |"}</Markdown>);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "2" })).toBeInTheDocument();
  });

  it("does not render raw HTML", () => {
    const { container } = render(<Markdown>{"hi <script>alert(1)</script> <b>x</b>"}</Markdown>);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
  });

  it("opens links in a new tab", () => {
    render(<Markdown>{"[go](https://example.com)"}</Markdown>);
    const a = screen.getByRole("link", { name: "go" });
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noreferrer");
  });

  it("renders images as links, never <img>", () => {
    const { container } = render(<Markdown>{"![A chart](https://example.com/c.png) ![bad](javascript:alert(1))"}</Markdown>);
    expect(container.querySelector("img")).toBeNull();
    const a = screen.getByRole("link", { name: "A chart" });
    expect(a).toHaveAttribute("href", "https://example.com/c.png");
    expect(a).toHaveAttribute("target", "_blank");
    expect(screen.queryByRole("link", { name: "bad" })).toBeNull();
    expect(screen.getByText("bad")).toBeInTheDocument();
  });
});

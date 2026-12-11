import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StageBar } from "./StageBar";

describe("StageBar", () => {
  it("marks stage 2 current, 1 done, the rest upcoming", () => {
    render(<StageBar current={2} round={1} failed={false} />);
    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(6);
    expect(items[0]).toHaveAttribute("data-state", "done");
    expect(items[1]).toHaveAttribute("aria-current", "step");
    expect(items[1]).toHaveAttribute("data-state", "current");
    expect(items[2]).toHaveAttribute("data-state", "upcoming");
    expect(items[5]).toHaveAttribute("data-state", "upcoming");
  });

  it("shows the research round on stage 1 when above 1", () => {
    render(<StageBar current={1} round={3} failed={false} />);
    expect(screen.getByText("Researching topic · round 3")).toBeInTheDocument();
  });

  it("does not add a round for round 1", () => {
    render(<StageBar current={1} round={1} failed={false} />);
    expect(screen.getByText("Researching topic")).toBeInTheDocument();
  });

  it("marks every stage done when completed at stage 6", () => {
    render(<StageBar current={6} round={1} failed={false} complete />);
    for (const li of screen.getAllByRole("listitem")) expect(li).toHaveAttribute("data-state", "done");
  });

  it("flags the current stage when failed", () => {
    render(<StageBar current={3} round={1} failed />);
    expect(screen.getAllByRole("listitem")[2]).toHaveAttribute("data-state", "failed");
  });

  it("shows a spinner on the current stage only while working", () => {
    const { rerender } = render(<StageBar current={2} round={1} failed={false} working />);
    const items = screen.getAllByRole("listitem");
    expect(items[1].querySelector('[aria-label="Working"]')).not.toBeNull();
    expect(screen.getAllByRole("img", { name: "Working" })).toHaveLength(1);
    rerender(<StageBar current={2} round={1} failed={false} />);
    expect(screen.queryByRole("img", { name: "Working" })).not.toBeInTheDocument();
  });

  it("shows no spinner on a failed stage", () => {
    render(<StageBar current={3} round={1} failed working />);
    expect(screen.queryByRole("img", { name: "Working" })).not.toBeInTheDocument();
  });
});

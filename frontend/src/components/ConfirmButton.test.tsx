import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ConfirmButton } from "./ConfirmButton";

function setup() {
  const onConfirm = vi.fn();
  render(
    <ConfirmButton
      label="Delete"
      confirmText="Delete this article for everyone?"
      confirmLabel="Delete it"
      onConfirm={onConfirm}
    />,
  );
  return { onConfirm, user: userEvent.setup() };
}

describe("ConfirmButton", () => {
  it("opens the popover without confirming", async () => {
    const { onConfirm, user } = setup();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText("Delete this article for everyone?")).toBeInTheDocument();
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("confirm calls onConfirm once and closes", async () => {
    const { onConfirm, user } = setup();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete it" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Delete this article for everyone?")).not.toBeInTheDocument();
  });

  it("Keep closes without confirming and returns focus", async () => {
    const { onConfirm, user } = setup();
    const trigger = screen.getByRole("button", { name: "Delete" });
    await user.click(trigger);
    await user.click(screen.getByRole("button", { name: "Keep" }));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.queryByText("Delete this article for everyone?")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("Esc closes without confirming and returns focus", async () => {
    const { onConfirm, user } = setup();
    const trigger = screen.getByRole("button", { name: "Delete" });
    await user.click(trigger);
    await user.keyboard("{Escape}");
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.queryByText("Delete this article for everyone?")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("closes when it becomes disabled while open, and cannot confirm", async () => {
    const onConfirm = vi.fn();
    const user = userEvent.setup();
    const el = (disabled: boolean) => (
      <ConfirmButton
        label="Delete"
        confirmText="Delete this article for everyone?"
        confirmLabel="Delete it"
        disabled={disabled}
        onConfirm={onConfirm}
      />
    );
    const { rerender } = render(el(false));
    await user.click(screen.getByRole("button", { name: "Delete" }));
    const confirm = screen.getByRole("button", { name: "Delete it" });
    rerender(el(true));
    expect(screen.queryByText("Delete this article for everyone?")).not.toBeInTheDocument();
    // A click that lands on the stale button must not fire.
    confirm.click();
    expect(onConfirm).not.toHaveBeenCalled();
  });
});

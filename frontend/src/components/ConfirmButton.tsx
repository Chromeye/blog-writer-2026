"use client";

import * as Popover from "@radix-ui/react-popover";
import { useState } from "react";
import { Button, type ButtonVariant } from "./Button";

type Props = {
  label: string;
  variant?: ButtonVariant;
  confirmText: string;
  confirmLabel: string;
  cancelLabel?: string;
  disabled?: boolean;
  onConfirm: () => void;
};

export function ConfirmButton({
  label,
  variant = "secondary",
  confirmText,
  confirmLabel,
  cancelLabel = "Keep",
  disabled,
  onConfirm,
}: Props) {
  const [openState, setOpen] = useState(false);
  // A control that turns disabled while its popover is open closes it and can't confirm.
  const open = openState && !disabled;
  return (
    <Popover.Root open={open} onOpenChange={(o) => setOpen(o && !disabled)}>
      <Popover.Trigger asChild>
        <Button variant={variant} disabled={disabled}>
          {label}
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={8}
          className="z-50 w-72 rounded-panel border border-border bg-surface p-4 shadow-lg"
        >
          <p className="mb-3 text-[15px] text-ink">{confirmText}</p>
          <div className="flex gap-2">
            <Button
              variant="primary"
              onClick={() => {
                setOpen(false);
                if (!disabled) onConfirm();
              }}
            >
              {confirmLabel}
            </Button>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              {cancelLabel}
            </Button>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

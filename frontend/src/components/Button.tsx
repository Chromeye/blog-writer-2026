import type { ButtonHTMLAttributes } from "react";

export type ButtonVariant = "primary" | "secondary" | "danger-text" | "link";

const base =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-control px-4 text-[15px] font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-link disabled:cursor-not-allowed disabled:opacity-50";

const variants: Record<ButtonVariant, string> = {
  primary: "bg-action text-white enabled:hover:bg-action-tint-text",
  secondary:
    "border border-border-input bg-surface text-ink enabled:hover:bg-subtle",
  "danger-text": "text-action-tint-text enabled:hover:bg-action-tint",
  link: "min-h-0 px-0 text-link underline-offset-2 enabled:hover:text-link-hover enabled:hover:underline",
};

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
};

export function Button({
  variant = "secondary",
  type = "button",
  className = "",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      className={`${base} ${variants[variant]} ${className}`}
      {...rest}
    />
  );
}

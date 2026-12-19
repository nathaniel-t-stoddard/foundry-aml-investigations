import clsx from "clsx";
import type { ButtonHTMLAttributes } from "react";

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Button({
  variant = "secondary",
  size = "md",
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md" }) {
  return (
    <button
      type="button"
      className={clsx(
        "inline-flex items-center justify-center gap-1.5 rounded-[4px] font-medium whitespace-nowrap transition-colors",
        "disabled:cursor-not-allowed disabled:opacity-45",
        size === "sm" ? "h-8 px-3 text-[13.5px]" : "h-9 px-3.5 text-[14px]",
        variant === "primary" && "bg-ink text-white hover:bg-ink-2",
        variant === "secondary" && "border border-rule bg-sheet text-ink hover:border-ink-2",
        variant === "ghost" && "text-ink-2 hover:bg-rule-soft",
        variant === "danger" && "border border-risk/40 bg-sheet text-risk hover:bg-risk-wash",
        className,
      )}
      {...props}
    />
  );
}

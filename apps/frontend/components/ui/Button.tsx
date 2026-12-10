import type { ButtonHTMLAttributes } from "react";

const VARIANTS = {
  primary: "bg-green text-white hover:bg-green2",
  secondary: "border border-line bg-white text-ink hover:bg-paper",
  danger: "border border-red/40 bg-white text-red hover:bg-red-bg",
} as const;

/**
 * Action button; shows `busyLabel` and blocks double submits while `busy`.
 * Full width by default (forms); pass `block={false}` for inline buttons.
 */
export function Button({
  busy = false,
  busyLabel,
  variant = "primary",
  block = true,
  children,
  className = "",
  ...rest
}: {
  busy?: boolean;
  busyLabel?: string;
  variant?: keyof typeof VARIANTS;
  block?: boolean;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...rest}
      disabled={busy || rest.disabled}
      aria-busy={busy || undefined}
      className={[
        "rounded-button px-4 py-2.5 font-semibold transition-colors disabled:opacity-60",
        block ? "w-full" : "",
        VARIANTS[variant],
        className,
      ].join(" ")}
    >
      {busy ? (busyLabel ?? children) : children}
    </button>
  );
}

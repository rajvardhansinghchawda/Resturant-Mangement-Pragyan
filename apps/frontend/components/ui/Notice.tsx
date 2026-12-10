import type { ReactNode } from "react";

const TONES = {
  info: "border-blue/30 bg-white text-ink",
  success: "border-green/30 bg-mint text-green",
  warning: "border-orange/40 bg-orange-bg text-ink",
  error: "border-red/40 bg-red-bg text-red",
} as const;

/** A short message box. Errors and warnings are announced to screen readers. */
export function Notice({ tone = "info", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return (
    <div
      role={tone === "error" || tone === "warning" ? "alert" : "status"}
      className={`rounded-card border px-4 py-3 ${TONES[tone]}`}
    >
      {children}
    </div>
  );
}

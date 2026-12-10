import type { ReactNode } from "react";

const TONES = {
  neutral: "bg-paper text-muted",
  good: "bg-mint text-green",
  warn: "bg-orange-bg text-orange",
  bad: "bg-red-bg text-red",
} as const;

export function Badge({ tone = "neutral", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}

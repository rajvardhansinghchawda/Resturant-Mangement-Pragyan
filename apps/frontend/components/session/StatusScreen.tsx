import type { ReactNode } from "react";

const TONES = {
  loading: "bg-mint text-green",
  warning: "bg-orange-bg text-orange",
  error: "bg-red-bg text-red",
} as const;

/** Full-page message used before the app shell can render (loading, suspended, error). */
export function StatusScreen({
  tone,
  title,
  description,
  requestId = null,
  action,
}: {
  tone: keyof typeof TONES;
  title: string;
  description: string;
  requestId?: string | null;
  action?: ReactNode;
}) {
  return (
    <main
      className="grid min-h-dvh place-items-center bg-paper p-4 tablet:p-6"
      aria-busy={tone === "loading" ? true : undefined}
    >
      <div className="w-full max-w-md rounded-card border border-line bg-white p-6 text-center shadow-card tablet:p-8">
        <span aria-hidden="true" className={`mx-auto mb-4 grid size-12 place-items-center rounded-full ${TONES[tone]}`}>
          {tone === "loading" ? (
            <span className="size-5 animate-spin rounded-full border-2 border-current border-t-transparent" />
          ) : (
            <span className="text-xl font-bold">!</span>
          )}
        </span>
        <h1 className="text-lg font-semibold">{title}</h1>
        <p className="mt-2 text-muted" role={tone === "loading" ? "status" : "alert"}>
          {description}
        </p>
        {requestId && <p className="mt-3 text-xs text-muted">Reference: {requestId}</p>}
        {action && <div className="mt-6">{action}</div>}
      </div>
    </main>
  );
}

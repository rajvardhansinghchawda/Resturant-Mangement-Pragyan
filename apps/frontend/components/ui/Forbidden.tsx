import { Card } from "./Card";

/**
 * The 403 state (build plan Sprint 1.8). Shown when the user lacks a permission
 * (`permission_denied`) or works at other outlets (`outlet_forbidden`). It says why and
 * what to do, never just "Error 403".
 */
export function Forbidden({
  reason = "permission",
  requestId = null,
}: {
  reason?: "permission" | "outlet";
  requestId?: string | null;
}) {
  return (
    <Card>
      <div className="flex flex-col items-center px-6 py-12 text-center" role="alert">
        <span aria-hidden="true" className="mb-4 grid size-12 place-items-center rounded-full bg-orange-bg text-orange">
          <svg viewBox="0 0 20 20" className="size-6" fill="none" stroke="currentColor" strokeWidth="1.6">
            <rect x="4.5" y="9" width="11" height="8" rx="1.5" />
            <path d="M7 9V6.5a3 3 0 0 1 6 0V9" />
          </svg>
        </span>
        <h2 className="text-base font-semibold">You don&apos;t have access to this</h2>
        <p className="mt-1 max-w-md text-muted">
          {reason === "outlet"
            ? "This belongs to an outlet you're not assigned to. Ask an Owner or Admin to add you to it."
            : "Your role doesn't include this. Ask an Owner or Admin if you need it."}
        </p>
        {requestId && <p className="mt-3 text-xs text-muted">Reference: {requestId}</p>}
      </div>
    </Card>
  );
}

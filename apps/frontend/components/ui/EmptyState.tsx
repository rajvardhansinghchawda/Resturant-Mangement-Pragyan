import type { ReactNode } from "react";

/** Every data view needs an empty state that says what happens next (PRD §17.4). */
export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center px-6 py-12 text-center">
      <span aria-hidden="true" className="mb-4 grid size-12 place-items-center rounded-full bg-mint text-green">
        <svg viewBox="0 0 20 20" className="size-6" fill="none" stroke="currentColor" strokeWidth="1.6">
          <path d="M4 10h12M10 4v12" strokeLinecap="round" />
        </svg>
      </span>
      <h2 className="text-base font-semibold">{title}</h2>
      <p className="mt-1 max-w-md text-muted">{description}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

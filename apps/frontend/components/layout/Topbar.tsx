"use client";

import { Suspense } from "react";
import { usePathname } from "next/navigation";
import type { Branding } from "@/lib/branding";
import { pageTitleFor } from "@/lib/nav";
import { DateChip } from "./DateChip";

export function Topbar({ branding, onOpenMenu }: { branding: Branding; onOpenMenu: () => void }) {
  const title = pageTitleFor(usePathname());

  return (
    <header className="sticky top-0 z-20 flex h-[76px] items-center gap-3 border-b border-line bg-paper/90 px-4 backdrop-blur tablet:px-6">
      <button
        type="button"
        onClick={onOpenMenu}
        aria-label="Open menu"
        aria-controls="sidebar"
        className="grid size-10 place-items-center rounded-button border border-line bg-white tablet:hidden"
      >
        <svg aria-hidden="true" viewBox="0 0 20 20" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.8">
          <path d="M3 5h14M3 10h14M3 15h14" strokeLinecap="round" />
        </svg>
      </button>

      <div className="min-w-0 flex-1">
        <p className="text-xs text-muted">Workspace / {title}</p>
        <h1 className="truncate text-lg font-semibold">{title}</h1>
      </div>

      <Suspense fallback={<span className="h-8 w-28 rounded-full bg-line" aria-hidden="true" />}>
        <DateChip timeZone={branding.timeZone} />
      </Suspense>
    </header>
  );
}

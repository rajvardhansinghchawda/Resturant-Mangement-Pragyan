"use client";

import { Suspense, type RefObject } from "react";
import { usePathname } from "next/navigation";
import type { Branding } from "@/lib/branding";
import { pageTitleFor } from "@/lib/nav";
import { DateChip } from "./DateChip";
import { UserMenu, type ShellUser } from "./UserMenu";

export function Topbar({
  branding,
  user,
  onLogout,
  drawerOpen = false,
  menuButtonRef,
  onOpenMenu,
}: {
  branding: Branding;
  user: ShellUser;
  onLogout: () => void;
  drawerOpen?: boolean;
  menuButtonRef?: RefObject<HTMLButtonElement | null>;
  onOpenMenu: () => void;
}) {
  const title = pageTitleFor(usePathname());

  return (
    <header className="sticky top-0 z-20 flex min-h-[64px] items-center gap-2 border-b border-line bg-paper/90 px-3 py-2 pt-[max(0.5rem,env(safe-area-inset-top))] backdrop-blur tablet:min-h-[76px] tablet:gap-3 tablet:px-6">
      <button
        ref={menuButtonRef}
        type="button"
        onClick={onOpenMenu}
        aria-label="Open menu"
        aria-expanded={drawerOpen}
        aria-controls="sidebar"
        className="grid size-10 shrink-0 place-items-center rounded-button border border-line bg-white nav:hidden"
      >
        <svg aria-hidden="true" viewBox="0 0 20 20" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.8">
          <path d="M3 5h14M3 10h14M3 15h14" strokeLinecap="round" />
        </svg>
      </button>

      <div className="min-w-0 flex-1">
        <p className="truncate text-xs text-muted">Workspace / {title}</p>
        <h1 className="text-base leading-tight font-semibold tablet:text-lg">{title}</h1>
      </div>

      <Suspense fallback={<span className="hidden h-8 w-28 rounded-full bg-line tablet:inline-block" aria-hidden="true" />}>
        <DateChip timeZone={branding.timeZone} />
      </Suspense>
      <UserMenu user={user} onLogout={onLogout} />
    </header>
  );
}

"use client";

import Link from "next/link";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

export type ShellUser = {
  fullName: string;
  email: string;
  roleName: string;
  /** "All outlets" for Owner/Admin, otherwise the assigned outlet names. */
  outlets: string;
};

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? (parts.at(-1)?.[0] ?? "") : "")).toUpperCase() || "?";
}

/** Top-bar button with the user's name and role; opens their details and "Log out". */
export function UserMenu({ user, onLogout }: { user: ShellUser; onLogout: () => void }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const root = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    return () => setOpen(false);
  }, []);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !root.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-2 rounded-button border border-line bg-white py-1 pr-3 pl-1"
      >
        <span aria-hidden="true" className="grid size-8 place-items-center rounded-full bg-mint text-xs font-semibold text-green">
          {initials(user.fullName)}
        </span>
        <span className="hidden text-left leading-tight tablet:block">
          <span className="block max-w-40 truncate font-medium">{user.fullName}</span>
          <span className="block text-xs text-muted">{user.roleName}</span>
        </span>
        <span className="sr-only tablet:hidden">Account: {user.fullName}</span>
      </button>

      {open && (
        <div
          id={panelId}
          className="absolute right-0 z-50 mt-2 w-64 rounded-card border border-line bg-white p-4 shadow-card"
        >
          <p className="truncate font-semibold">{user.fullName}</p>
          <p className="truncate text-xs text-muted">{user.email}</p>
          <dl className="mt-3 space-y-1 text-xs">
            <div className="flex justify-between gap-2">
              <dt className="text-muted">Role</dt>
              <dd className="font-medium">{user.roleName}</dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-muted">Outlets</dt>
              <dd className="truncate text-right font-medium">{user.outlets || "None"}</dd>
            </div>
          </dl>
          <Link href="/account/pin" onClick={() => setOpen(false)} className="mt-4 block rounded-button border border-line px-3 py-2 text-center font-medium hover:bg-paper">
            Approval PIN
          </Link>
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              onLogout();
            }}
            className="mt-2 w-full rounded-button border border-line px-3 py-2 font-medium text-red hover:bg-red-bg"
          >
            Log out
          </button>
        </div>
      )}
    </div>
  );
}

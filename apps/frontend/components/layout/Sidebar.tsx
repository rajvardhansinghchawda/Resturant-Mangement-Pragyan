"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { PermissionSet } from "@/lib/auth/permissions";
import type { Branding } from "@/lib/branding";
import { visibleNav, type NavItem } from "@/lib/nav";

function isActive(item: NavItem, pathname: string): boolean {
  return item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
}

export function Sidebar({
  branding,
  permissions,
  open,
  onNavigate,
  onClose,
}: {
  branding: Branding;
  /** Items the user lacks every permission for are not drawn at all. */
  permissions: PermissionSet;
  open: boolean;
  onNavigate: () => void;
  onClose?: () => void;
}) {
  const pathname = usePathname();

  return (
    <aside
      id="sidebar"
      aria-label="Main navigation"
      className={[
        "fixed inset-y-0 left-0 z-40 flex w-[min(280px,85dvw)] flex-col bg-sidebar text-white transition-[transform,visibility] duration-200",
        "pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]",
        "nav:visible nav:shadow-none nav:sticky nav:top-0 nav:h-dvh nav:w-auto nav:translate-x-0 nav:pt-0 nav:pb-0",
        // Closed, the drawer is also invisible: its links leave the tab order and the screen reader.
        open ? "visible translate-x-0 shadow-2xl" : "invisible -translate-x-full",
      ].join(" ")}
    >
      <div className="flex items-center justify-between gap-2 px-5 py-6">
        <div className="flex min-w-0 items-center gap-3">
          <span
            aria-hidden="true"
            className="grid size-10 shrink-0 place-items-center rounded-button bg-lime text-lg font-bold text-sidebar"
          >
            {branding.initial}
          </span>
          <div className="min-w-0">
            <p className="truncate font-semibold">{branding.name}</p>
            {branding.subtitle && <p className="truncate text-xs text-white/70">{branding.subtitle}</p>}
          </div>
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation"
            className="rounded-button px-2 py-1 text-xs text-white/80 hover:bg-white/10 nav:hidden"
          >
            Close
          </button>
        )}
      </div>

      <nav className="flex-1 overflow-y-auto overscroll-contain px-3 pb-6">
        {visibleNav(permissions).map((group) => (
          <div key={group.label} className="mt-4 first:mt-0">
            <p className="px-3 pb-2 text-[11px] font-semibold tracking-wider text-white/70 uppercase">
              {group.label}
            </p>
            <ul className="space-y-1">
              {group.items.map((item) => {
                if (!item.available) {
                  return (
                    <li key={item.href}>
                      <span
                        aria-disabled="true"
                        className="flex items-center justify-between rounded-button px-3 py-2 text-white/55"
                      >
                        {item.label}
                        <span className="text-[10px] tracking-wide uppercase">Soon</span>
                      </span>
                    </li>
                  );
                }
                const active = isActive(item, pathname);
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      onClick={onNavigate}
                      aria-current={active ? "page" : undefined}
                      className={[
                        "block rounded-button px-3 py-2 transition-colors",
                        active ? "bg-lime font-semibold text-sidebar" : "text-white/85 hover:bg-white/10",
                      ].join(" ")}
                    >
                      {item.label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
    </aside>
  );
}

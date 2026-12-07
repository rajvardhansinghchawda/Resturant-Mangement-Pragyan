"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { Branding } from "@/lib/branding";
import { NAV_GROUPS, type NavItem } from "@/lib/nav";

function isActive(item: NavItem, pathname: string): boolean {
  return item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
}

export function Sidebar({
  branding,
  open,
  onNavigate,
}: {
  branding: Branding;
  open: boolean;
  onNavigate: () => void;
}) {
  const pathname = usePathname();

  return (
    <aside
      id="sidebar"
      aria-label="Main navigation"
      className={[
        "fixed inset-y-0 left-0 z-40 flex w-[248px] flex-col bg-sidebar text-white transition-transform",
        "tablet:sticky tablet:top-0 tablet:h-screen tablet:w-auto tablet:translate-x-0",
        open ? "translate-x-0" : "-translate-x-full",
      ].join(" ")}
    >
      <div className="flex items-center gap-3 px-5 py-6">
        <span
          aria-hidden="true"
          className="grid size-10 shrink-0 place-items-center rounded-button bg-lime text-lg font-bold text-sidebar"
        >
          {branding.initial}
        </span>
        <div className="min-w-0">
          <p className="truncate font-semibold">{branding.name}</p>
          {branding.subtitle && <p className="truncate text-xs text-white/60">{branding.subtitle}</p>}
        </div>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 pb-6">
        {NAV_GROUPS.map((group) => (
          <div key={group.label} className="mt-4 first:mt-0">
            <p className="px-3 pb-2 text-[11px] font-semibold tracking-wider text-white/50 uppercase">
              {group.label}
            </p>
            <ul className="space-y-1">
              {group.items.map((item) => {
                if (!item.available) {
                  return (
                    <li key={item.href}>
                      <span
                        aria-disabled="true"
                        className="flex items-center justify-between rounded-button px-3 py-2 text-white/40"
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

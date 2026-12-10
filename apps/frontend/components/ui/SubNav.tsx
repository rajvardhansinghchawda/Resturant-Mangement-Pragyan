"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export type SubNavItem = { label: string; href: string; show?: boolean };

/** Tabs across the top of a module (Settings, Menu). The exact path is the active tab. */
export function SubNav({ label, items }: { label: string; items: SubNavItem[] }) {
  const pathname = usePathname();
  return (
    <nav aria-label={label} className="mb-5 overflow-x-auto border-b border-line">
      <ul className="flex gap-1 whitespace-nowrap">
        {items
          .filter((item) => item.show !== false)
          .map((item) => {
            const active = pathname === item.href;
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={[
                    "-mb-px inline-block border-b-2 px-3 py-2.5 transition-colors",
                    active ? "border-green font-semibold text-green" : "border-transparent text-muted hover:text-ink",
                  ].join(" ")}
                >
                  {item.label}
                </Link>
              </li>
            );
          })}
      </ul>
    </nav>
  );
}

/**
 * Sidebar navigation (PRD §5.1, §17.1), limited to Phase 1 modules.
 * `available: false` items render muted and unlinked until their sprint ships.
 * Visibility per role comes from /tenant/context permissions in Sprint 1; hiding a link
 * is cosmetic, the API still enforces every permission.
 */
export type NavItem = { label: string; href: string; available: boolean };
export type NavGroup = { label: string; items: NavItem[] };

export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Workspace",
    items: [
      { label: "Overview", href: "/", available: true },
      { label: "Orders", href: "/orders", available: false },
      { label: "POS & Billing", href: "/pos", available: false },
      { label: "Kitchen", href: "/kitchen", available: false },
      { label: "Inventory", href: "/inventory", available: false },
      { label: "Menu", href: "/menu", available: false },
    ],
  },
  {
    label: "Insights",
    items: [
      { label: "Reports", href: "/reports", available: false },
      { label: "Settings", href: "/settings", available: false },
    ],
  },
];

export function pageTitleFor(pathname: string): string {
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      if (item.href === "/" ? pathname === "/" : pathname.startsWith(item.href)) {
        return item.label;
      }
    }
  }
  return "Overview";
}

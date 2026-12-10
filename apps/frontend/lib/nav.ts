/**
 * Sidebar navigation (PRD §5.1, §17.1), limited to Phase 1 modules.
 *
 * - `available: false` items render muted and unlinked until their sprint ships.
 * - `anyOf` lists the permission codes (build plan §3) that make an item visible: the user
 *   needs at least one of them. `null` = every signed-in member (Overview is everyone's
 *   home page). Hiding a link is cosmetic; the API still enforces every permission.
 */
import { canAny, type PermissionSet } from "@/lib/auth/permissions";

export type NavItem = {
  label: string;
  href: string;
  available: boolean;
  anyOf: readonly string[] | null;
};
export type NavGroup = { label: string; items: NavItem[] };

export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Workspace",
    items: [
      { label: "Overview", href: "/", available: true, anyOf: null },
      { label: "Orders", href: "/orders", available: true, anyOf: ["orders.view"] },
      { label: "POS", href: "/pos", available: true, anyOf: ["orders.create", "billing.settle"] },
      { label: "Kitchen", href: "/kitchen", available: true, anyOf: ["kitchen.view"] },
      { label: "Bills", href: "/bills", available: true, anyOf: ["billing.settle"] },
      { label: "Cash drawer", href: "/cash", available: true, anyOf: ["cash_session.own", "cash_session.manage"] },
      { label: "Inventory", href: "/inventory", available: true, anyOf: ["inventory.view"] },
      { label: "Menu", href: "/menu", available: true, anyOf: ["menu.edit", "menu.availability"] },
    ],
  },
  {
    label: "Insights",
    items: [
      {
        label: "Reports",
        href: "/reports",
        available: true,
        anyOf: ["reports.view", "reports.own_session", "reports.inventory"],
      },
      { label: "Settings", href: "/settings", available: true, anyOf: ["settings.manage"] },
    ],
  },
];

/** The groups and items this user may see; groups left empty are dropped. */
export function visibleNav(perms: PermissionSet, groups: NavGroup[] = NAV_GROUPS): NavGroup[] {
  return groups
    .map((group) => ({ ...group, items: group.items.filter((item) => canAny(perms, item.anyOf)) }))
    .filter((group) => group.items.length > 0);
}

export function pageTitleFor(pathname: string): string {
  if (pathname.startsWith("/account")) return "Your account";
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      if (item.href === "/" ? pathname === "/" : pathname.startsWith(item.href)) {
        return item.label;
      }
    }
  }
  return "Overview";
}

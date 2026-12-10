"use client";

import { useCan } from "@/components/session/SessionProvider";
import { SubNav } from "@/components/ui/SubNav";

export function MenuNav() {
  const canEdit = useCan("menu.edit");
  const canSwitch = useCan("menu.availability");
  return (
    <SubNav
      label="Menu sections"
      items={[
        { label: "Items", href: "/menu" },
        { label: "Available today", href: "/menu/availability", show: canSwitch },
        { label: "Categories", href: "/menu/categories", show: canEdit },
        { label: "Modifier groups", href: "/menu/modifiers", show: canEdit },
        { label: "Import CSV", href: "/menu/import", show: canEdit },
      ]}
    />
  );
}

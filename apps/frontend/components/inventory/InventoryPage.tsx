"use client";

import type { ReactNode } from "react";
import { useCan } from "@/components/session/SessionProvider";
import { RequirePermission } from "@/components/session/RequirePermission";
import { SubNav } from "@/components/ui/SubNav";
import { INVENTORY } from "@/lib/inventory/api";

export function InventoryNav() {
  const canReceive = useCan(INVENTORY.receive);
  const canWaste = useCan(INVENTORY.wastage, INVENTORY.wastageApprove);
  const canAdjust = useCan(INVENTORY.adjust, INVENTORY.adjustApprove);
  return (
    <SubNav
      label="Inventory sections"
      items={[
        { label: "Stock", href: "/inventory" },
        { label: "Ingredients", href: "/inventory/ingredients" },
        { label: "Recipes", href: "/inventory/recipes" },
        { label: "Movements", href: "/inventory/movements" },
        { label: "Receive goods", href: "/inventory/receive", show: canReceive },
        { label: "Wastage", href: "/inventory/wastage", show: canWaste },
        { label: "Adjustments", href: "/inventory/adjustments", show: canAdjust },
        { label: "Stock count", href: "/inventory/counts", show: canAdjust },
      ]}
    />
  );
}

/** Frame for the inventory screens. `anyOf` narrows a screen to the people who use it. */
export function InventoryPage({ anyOf = [INVENTORY.view], children }: { anyOf?: string[]; children: ReactNode }) {
  return (
    <RequirePermission anyOf={anyOf}>
      <InventoryNav />
      {children}
    </RequirePermission>
  );
}

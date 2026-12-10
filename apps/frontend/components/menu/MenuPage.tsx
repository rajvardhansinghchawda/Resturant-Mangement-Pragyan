"use client";

import type { ReactNode } from "react";
import { RequirePermission } from "@/components/session/RequirePermission";
import { MenuNav } from "./MenuNav";

/** Frame for the menu screens. `anyOf` narrows a screen to the people who use it. */
export function MenuPage({ anyOf = ["menu.view"], children }: { anyOf?: string[]; children: ReactNode }) {
  return (
    <RequirePermission anyOf={anyOf}>
      <MenuNav />
      {children}
    </RequirePermission>
  );
}

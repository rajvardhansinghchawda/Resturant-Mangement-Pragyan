"use client";

import type { ReactNode } from "react";
import { RequirePermission } from "@/components/session/RequirePermission";
import { SettingsNav } from "./SettingsNav";

/** Frame for every settings screen: Owner/Admin only (settings.manage), with the tabs. */
export function SettingsPage({ children }: { children: ReactNode }) {
  return (
    <RequirePermission anyOf={["settings.manage"]}>
      <SettingsNav />
      {children}
    </RequirePermission>
  );
}

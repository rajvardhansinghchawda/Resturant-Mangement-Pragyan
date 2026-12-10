"use client";

import { SubNav } from "@/components/ui/SubNav";

export function SettingsNav() {
  return (
    <SubNav
      label="Settings sections"
      items={[
        { label: "Go-live checklist", href: "/settings" },
        { label: "Business profile", href: "/settings/profile" },
        { label: "Outlets", href: "/settings/outlets" },
        { label: "Floor & kitchen", href: "/settings/floor" },
        { label: "Tax", href: "/settings/tax" },
        { label: "Invoice numbering", href: "/settings/invoices" },
      ]}
    />
  );
}

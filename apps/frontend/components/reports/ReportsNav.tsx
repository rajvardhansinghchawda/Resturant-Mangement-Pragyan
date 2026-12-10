"use client";

import { useCan } from "@/components/session/SessionProvider";
import { SubNav } from "@/components/ui/SubNav";

export function ReportsNav() {
  const canDayEnd = useCan("reports.view");
  return (
    <SubNav
      label="Report sections"
      items={[
        { label: "Reports", href: "/reports" },
        { label: "Day-end", href: "/reports/day-end", show: canDayEnd },
      ]}
    />
  );
}

"use client";

import { useCan, useSession } from "@/components/session/SessionProvider";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Dashboard } from "./Dashboard";
import { LowStock } from "./LowStock";

/**
 * Everyone's home page. Roles with `dashboard.view` (Owner, Admin, Manager) get today's
 * sales dashboard; the others get a short welcome (their screens are in the menu).
 */
export function Overview() {
  const { me } = useSession();
  const canSeeDashboard = useCan("dashboard.view");
  const canSeeStock = useCan("inventory.view");

  if (canSeeDashboard) {
    return (
      <>
        <Dashboard />
        {canSeeStock && <LowStock />}
      </>
    );
  }
  const where = me.all_outlets ? "all outlets" : me.outlets.map((o) => o.name).join(", ") || "no outlet yet";
  return (
    <>
      {canSeeStock && <LowStock />}
      <Card>
        <EmptyState
          title={`Welcome, ${me.user.full_name.split(" ")[0] || me.user.full_name}`}
          description={`You're signed in as ${me.role_name} for ${where}. The screens for your role will appear in the menu as they're switched on.`}
        />
      </Card>
    </>
  );
}

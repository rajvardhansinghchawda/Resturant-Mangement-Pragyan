import { ReportsNav } from "@/components/reports/ReportsNav";
import { ReportsScreen } from "@/components/reports/ReportsScreen";
import { RequirePermission } from "@/components/session/RequirePermission";

export default function ReportsPage() {
  return (
    <RequirePermission anyOf={["reports.view", "reports.own_session", "reports.inventory"]}>
      <ReportsNav />
      <ReportsScreen />
    </RequirePermission>
  );
}

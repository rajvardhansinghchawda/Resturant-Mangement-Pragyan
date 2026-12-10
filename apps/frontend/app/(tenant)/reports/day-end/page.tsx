import { DayEndScreen } from "@/components/reports/DayEndScreen";
import { ReportsNav } from "@/components/reports/ReportsNav";
import { RequirePermission } from "@/components/session/RequirePermission";

export default function DayEndPage() {
  return (
    <RequirePermission anyOf={["reports.view"]}>
      <ReportsNav />
      <DayEndScreen />
    </RequirePermission>
  );
}

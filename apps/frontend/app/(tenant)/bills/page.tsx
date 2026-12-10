import { BillsHistory } from "@/components/billing/BillsHistory";
import { RequirePermission } from "@/components/session/RequirePermission";

export default function BillsPage() {
  return (
    <RequirePermission anyOf={["billing.settle"]}>
      <BillsHistory />
    </RequirePermission>
  );
}

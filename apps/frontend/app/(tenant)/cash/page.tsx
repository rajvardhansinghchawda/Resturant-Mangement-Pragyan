import { CashDrawer } from "@/components/billing/CashDrawer";
import { RequirePermission } from "@/components/session/RequirePermission";

export default function CashPage() {
  return (
    <RequirePermission anyOf={["cash_session.own", "cash_session.manage"]}>
      <CashDrawer />
    </RequirePermission>
  );
}

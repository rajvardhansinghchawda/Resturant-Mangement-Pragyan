import { PosScreen } from "@/components/pos/PosScreen";
import { RequirePermission } from "@/components/session/RequirePermission";

/** Order taking (build plan Sprint 3). Billing joins this screen in Sprint 4. */
export default function PosPage() {
  return (
    <RequirePermission anyOf={["orders.create"]}>
      <PosScreen />
    </RequirePermission>
  );
}

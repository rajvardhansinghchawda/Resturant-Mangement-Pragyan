import { KitchenDisplay } from "@/components/kitchen/KitchenDisplay";
import { RequirePermission } from "@/components/session/RequirePermission";

export default function KitchenPage() {
  return (
    <RequirePermission anyOf={["kitchen.view"]}>
      <KitchenDisplay />
    </RequirePermission>
  );
}

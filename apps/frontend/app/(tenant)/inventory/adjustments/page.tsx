import { InventoryPage } from "@/components/inventory/InventoryPage";
import { StockOutScreen } from "@/components/inventory/StockOut";

export default function InventoryAdjustmentsPage() {
  return (
    <InventoryPage anyOf={["inventory.adjust", "inventory.adjust.approve"]}>
      <StockOutScreen kind="ADJUSTMENT" />
    </InventoryPage>
  );
}

import { InventoryPage } from "@/components/inventory/InventoryPage";
import { StockCountsScreen } from "@/components/inventory/StockCounts";

export default function InventoryCountsPage() {
  return (
    <InventoryPage anyOf={["inventory.adjust", "inventory.adjust.approve"]}>
      <StockCountsScreen />
    </InventoryPage>
  );
}

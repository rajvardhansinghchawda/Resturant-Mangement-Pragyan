import { InventoryPage } from "@/components/inventory/InventoryPage";
import { StockOutScreen } from "@/components/inventory/StockOut";

export default function InventoryWastagePage() {
  return (
    <InventoryPage anyOf={["inventory.wastage.record", "inventory.wastage.approve"]}>
      <StockOutScreen kind="WASTAGE" />
    </InventoryPage>
  );
}

import { InventoryPage } from "@/components/inventory/InventoryPage";
import { ReceiveGoods } from "@/components/inventory/ReceiveGoods";

export default function InventoryReceivePage() {
  return (
    <InventoryPage anyOf={["inventory.receive"]}>
      <ReceiveGoods />
    </InventoryPage>
  );
}

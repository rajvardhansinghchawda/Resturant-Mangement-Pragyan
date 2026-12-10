import { OrdersQueue } from "@/components/orders/OrdersQueue";
import { RequirePermission } from "@/components/session/RequirePermission";

export default function OrdersPage() {
  return (
    <RequirePermission anyOf={["orders.view"]}>
      <OrdersQueue />
    </RequirePermission>
  );
}

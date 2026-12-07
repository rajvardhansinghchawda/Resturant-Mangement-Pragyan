import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";

export default function OverviewPage() {
  return (
    <Card>
      <EmptyState
        title="No sales yet today"
        description="Today's sales, orders, payments and low-stock alerts will show here once the restaurant starts taking orders."
      />
    </Card>
  );
}

"use client";

import { formatINR } from "@/lib/money";
import { STATUS_LABELS, type Floor, type FloorTable } from "@/lib/orders/api";

const STATE_STYLES: Record<FloorTable["state"], string> = {
  FREE: "border-line bg-white hover:border-green2",
  OCCUPIED: "border-orange bg-orange-bg",
  BILL_PRINTED: "border-blue bg-white",
};

/**
 * The floor: every table by area with its state (worked out from open orders, §9.7).
 * A free table starts a new order there; an occupied one opens its order.
 */
export function TablePicker({
  floor,
  selected,
  onFree,
  onOccupied,
}: {
  floor: Floor;
  selected: string | null;
  onFree: (table: FloorTable) => void;
  onOccupied: (table: FloorTable) => void;
}) {
  if (floor.areas.every((a) => a.tables.length === 0)) {
    return <p className="text-muted">This outlet has no tables yet. Add them in Settings → Floor.</p>;
  }
  return (
    <div className="grid gap-4">
      {floor.areas
        .filter((a) => a.tables.length > 0)
        .map((area) => (
          <section key={area.public_id ?? "other"} aria-label={area.name}>
            <h3 className="mb-2 font-semibold">{area.name}</h3>
            <ul className="grid grid-cols-[repeat(auto-fill,minmax(108px,1fr))] gap-2">
              {area.tables.map((table) => (
                <li key={table.public_id}>
                  <button
                    type="button"
                    aria-pressed={selected === table.public_id}
                    onClick={() => (table.state === "FREE" ? onFree(table) : onOccupied(table))}
                    className={[
                      "flex min-h-20 w-full flex-col items-start rounded-card border-2 p-2 text-left",
                      STATE_STYLES[table.state],
                      selected === table.public_id ? "ring-2 ring-green" : "",
                    ].join(" ")}
                  >
                    <span className="font-bold">{table.code}</span>
                    {table.order ? (
                      <span className="text-xs">
                        #{table.order.order_no ?? "draft"} · {STATUS_LABELS[table.order.status as keyof typeof STATUS_LABELS] ?? table.order.status}
                        <br />
                        {formatINR(table.order.subtotal)}
                        {table.order.is_on_hold ? " · on hold" : ""}
                      </span>
                    ) : (
                      <span className="text-xs text-muted">{table.seats} seats · free</span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
    </div>
  );
}

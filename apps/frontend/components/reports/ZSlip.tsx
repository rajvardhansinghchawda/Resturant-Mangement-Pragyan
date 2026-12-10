import { formatDate, formatTime } from "@/lib/format/date";
import { PAYMENT_METHOD_LABELS, type PaymentMethod } from "@/lib/billing/api";
import { formatINR } from "@/lib/money";
import type { DayEnd } from "@/lib/reports/api";
import type { BillPaper } from "@/components/billing/BillSlip";

const row = { display: "flex", justifyContent: "space-between", gap: "2mm" } as const;
const centre = { textAlign: "center" } as const;
const bold = { fontWeight: 800 } as const;

function Line({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div style={{ ...row, fontWeight: strong ? 800 : undefined }}>
      <span>{label}</span>
      <span style={{ textAlign: "right", whiteSpace: "nowrap" }}>{value}</span>
    </div>
  );
}

const method = (code: string) => PAYMENT_METHOD_LABELS[code as PaymentMethod] ?? code;

/**
 * The Z-report as printed (build plan §11). The figures are as they are now; if they
 * differ from what was closed, it says so and shows both (edge case RP2).
 */
export function ZSlip({ day, paper }: { day: DayEnd; paper: BillPaper }) {
  const s = day.summary;
  return (
    <div className="bill-print" data-width={paper} data-testid="z-slip">
      {day.duplicate && <div style={{ ...centre, ...bold }}>DUPLICATE</div>}
      <div style={{ ...centre, ...bold, fontSize: "1.25em" }}>Z-REPORT</div>
      <div style={centre}>{day.outlet_name}</div>
      <div style={centre}>{formatDate(`${day.business_date}T12:00:00+05:30`)}</div>
      {day.close && (
        <div style={centre}>
          Closed {formatDate(day.close.closed_at)} {formatTime(day.close.closed_at)} by {day.close.closed_by}
        </div>
      )}
      {day.changes.length > 0 && (
        <>
          <hr />
          <div style={{ ...centre, ...bold }}>*** REVISED AFTER CLOSE ***</div>
          {day.changes.map((c) => (
            <div key={c.label}>
              {c.label}: was {c.at_close}, now {c.now}
            </div>
          ))}
        </>
      )}
      <hr />
      <Line label="Bills" value={String(s.sales.invoices)} />
      {s.first_invoice_no && <Line label="From" value={s.first_invoice_no} />}
      {s.last_invoice_no && <Line label="To" value={s.last_invoice_no} />}
      <hr />
      <Line label="Gross sales" value={formatINR(s.sales.gross)} />
      <Line label={`Discounts (${s.discounted_bills})`} value={formatINR(s.sales.discounts)} />
      <Line label={`Complimentary (${s.complimentary_bills})`} value={formatINR(s.sales.complimentary)} />
      <Line label="Net sales" value={formatINR(s.sales.net)} strong />
      {s.tax.map((t) => (
        <Line key={`${t.component}-${t.rate}`} label={`${t.component} ${t.rate}%`} value={formatINR(t.amount)} />
      ))}
      <Line label="Service charge" value={formatINR(s.sales.service_charge)} />
      <Line label="Round off" value={formatINR(s.sales.round_off)} />
      <Line label="TOTAL BILLED" value={formatINR(s.sales.total_billed)} strong />
      <hr />
      <div style={bold}>Money received</div>
      {s.payments.map((p) => (
        <div key={p.method}>
          <Line label={method(p.method)} value={formatINR(p.received)} />
          {p.refunded !== "0.00" && <Line label={`  refunded`} value={`-${formatINR(p.refunded)}`} />}
        </div>
      ))}
      <Line label="Collections" value={formatINR(s.collections)} strong />
      <Line label={`Outstanding (${s.sales.outstanding_count})`} value={formatINR(s.sales.outstanding)} />
      {s.from_other_sessions.map((o) => (
        <div key={`${o.session_date}-${o.method}`}>
          {method(o.method)} {formatINR(o.amount)} taken in a drawer opened on{" "}
          {formatDate(`${o.session_date}T12:00:00+05:30`)}
        </div>
      ))}
      <hr />
      <Line label={`Voided bills (${s.voids.count})`} value={formatINR(s.voids.total)} />
      <Line label={`Refunds (${s.refunds.count})`} value={formatINR(s.refunds.total)} />
      <Line label={`Cancelled after KOT (${s.cancelled_after_kot.count})`} value={formatINR(s.cancelled_after_kot.total)} />
      <hr />
      <div style={bold}>Cash drawers</div>
      {s.cash_sessions.map((c) => (
        <div key={c.session}>
          <div>{c.cashier}</div>
          <Line label="  Expected" value={formatINR(c.expected_cash)} />
          {c.counted_cash !== null && <Line label="  Counted" value={formatINR(c.counted_cash)} />}
          {c.variance !== null && <Line label="  Difference" value={formatINR(c.variance)} />}
        </div>
      ))}
      <Line label="Total difference" value={formatINR(s.cash_variance)} strong />
      <hr />
      <div style={bold}>Top items</div>
      {s.top_items.map((i) => (
        <Line key={i.name} label={`${i.name} × ${Number(i.quantity)}`} value={formatINR(i.net)} />
      ))}
      <hr />
      <Line label="KOTs" value={String(s.kitchen.tickets)} />
      {s.kitchen.average_prep_minutes && <Line label="Average prep" value={`${s.kitchen.average_prep_minutes} min`} />}
      {day.close?.carried_orders.map((o) => (
        <div key={o.order}>
          Carried over: order {o.order_no ?? "(draft)"} - {o.reason}
        </div>
      ))}
      {day.close?.note && <div>Note: {day.close.note}</div>}
    </div>
  );
}

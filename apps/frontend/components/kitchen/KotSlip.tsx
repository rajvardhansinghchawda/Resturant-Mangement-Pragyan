"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/Button";
import { isApiError } from "@/lib/api/errors";
import { formatTime } from "@/lib/format/date";
import { printTicket, TYPE_LABELS, type TicketPrint } from "@/lib/orders/api";

export type PaperWidth = "58" | "80";
const WIDTH_KEY = "kot.paper_width";

/** The paper width this device prints on (a per-device choice, kept in localStorage). */
export function readPaperWidth(): PaperWidth {
  if (typeof window === "undefined") return "80";
  return window.localStorage.getItem(WIDTH_KEY) === "58" ? "58" : "80";
}

export function writePaperWidth(width: PaperWidth): void {
  window.localStorage.setItem(WIDTH_KEY, width);
  window.dispatchEvent(new Event("kot-paper-width"));
}

function subscribe(onChange: () => void) {
  window.addEventListener("kot-paper-width", onChange);
  return () => window.removeEventListener("kot-paper-width", onChange);
}

export function usePaperWidth(): PaperWidth {
  return useSyncExternalStore(subscribe, readPaperWidth, () => "80");
}

/**
 * One KOT as printed (build plan §9.5): outlet, KOT and order number, table or order
 * type, time, who sent it, each line with quantity, variant, modifiers and notes.
 * CANCEL slips say so in large letters; second and later prints say REPRINT.
 */
export function KotSlip({ ticket, width }: { ticket: TicketPrint; width: PaperWidth }) {
  const where = ticket.table_code ? `Table ${ticket.table_code}` : TYPE_LABELS[ticket.order_type as keyof typeof TYPE_LABELS] ?? ticket.order_type;
  return (
    <div className="kot-print" data-width={width} data-testid="kot-slip">
      <div style={{ textAlign: "center", fontWeight: 700 }}>{ticket.outlet_name}</div>
      <div style={{ textAlign: "center" }}>{ticket.station_name}</div>
      {ticket.kind === "CANCEL" && <div style={{ textAlign: "center", fontSize: "1.6em", fontWeight: 800 }}>*** CANCEL ***</div>}
      {ticket.reprint && <div style={{ textAlign: "center", fontWeight: 800 }}>REPRINT</div>}
      <hr />
      <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700 }}>
        <span>KOT {ticket.kot_no}</span>
        <span>Order #{ticket.order_no ?? "-"}</span>
      </div>
      <div style={{ display: "flex", justifyContent: "space-between" }}>
        <span style={{ fontWeight: 700 }}>{where}</span>
        <span>{formatTime(ticket.created_at)}</span>
      </div>
      {ticket.customer_name && <div>{ticket.customer_name}</div>}
      {ticket.sent_by && <div>By {ticket.sent_by}</div>}
      <hr />
      {ticket.lines.map((line, i) => (
        <div key={i} style={{ marginBottom: "1.5mm", textDecoration: line.cancelled ? "line-through" : undefined }}>
          <div style={{ fontWeight: 700 }}>
            {formatQty(line.quantity)} x {line.name}
            {line.variant_name ? ` (${line.variant_name})` : ""}
          </div>
          {line.modifiers.map((m) => (
            <div key={m.id}>&nbsp;&nbsp;+ {m.name}</div>
          ))}
          {line.notes && <div>&nbsp;&nbsp;» {line.notes}</div>}
        </div>
      ))}
      {ticket.order_notes && (
        <>
          <hr />
          <div>Note: {ticket.order_notes}</div>
        </>
      )}
    </div>
  );
}

/** "2.000" -> "2", "0.500" -> "0.5" */
export function formatQty(quantity: string): string {
  return String(Number(quantity));
}

/**
 * "Print KOT" for one ticket: counts the print on the server (a reprint is audited),
 * then opens the browser print dialog with only the slip on the page.
 */
export function PrintKotButton({ ticketId, label = "Print KOT", onError }: { ticketId: string; label?: string; onError?: (message: string) => void }) {
  const width = usePaperWidth();
  const [ticket, setTicket] = useState<TicketPrint | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!ticket) return;
    const done = () => setTicket(null);
    window.addEventListener("afterprint", done, { once: true });
    window.print();
    return () => window.removeEventListener("afterprint", done);
  }, [ticket]);

  return (
    <>
      <Button
        block={false}
        variant="secondary"
        busy={busy}
        busyLabel="Printing…"
        className="px-3 py-1.5 text-sm"
        onClick={async () => {
          setBusy(true);
          try {
            setTicket(await printTicket(ticketId));
          } catch (err) {
            if (!isApiError(err)) throw err;
            onError?.(err.message);
          } finally {
            setBusy(false);
          }
        }}
      >
        {label}
      </Button>
      {ticket && createPortal(<KotSlip ticket={ticket} width={width} />, document.body)}
    </>
  );
}

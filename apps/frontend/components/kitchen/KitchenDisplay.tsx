"use client";

import { useEffect, useState } from "react";
import { useCan } from "@/components/session/SessionProvider";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { SelectField } from "@/components/ui/SelectField";
import { isApiError } from "@/lib/api/errors";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { usePolling } from "@/lib/data/usePolling";
import { formatTime } from "@/lib/format/date";
import { orderPaths, setTicketStatus, TYPE_LABELS, type Ticket } from "@/lib/orders/api";
import { ageLabel, ageMinutes, ageTone, nextStep, type AgeTone } from "@/lib/orders/kitchen";
import type { OutletSettings, Station } from "@/lib/settings/api";
import { formatQty, PrintKotButton, usePaperWidth, writePaperWidth } from "./KotSlip";

const POLL_MS = 5000;

const AGE_STYLES: Record<AgeTone, string> = {
  fresh: "border-line bg-white",
  amber: "border-orange bg-orange-bg",
  red: "border-red bg-red-bg",
};

const STATUS_LABEL: Record<string, string> = { NEW: "New", PREPARING: "Preparing", READY: "Ready", DONE: "Done" };
const STATUS_PILL: Record<string, string> = {
  NEW: "bg-blue-bg text-blue",
  PREPARING: "bg-orange-bg text-orange",
  READY: "bg-mint text-green",
  DONE: "bg-paper text-muted",
};

/**
 * Kitchen display (build plan task 3.6, §9.5). Reads the live tickets every 5 s; a tap
 * moves a ticket one step. Two cooks tapping the same ticket: one wins, the other sees
 * "already ready" and the screen refreshes (edge case O6).
 */
export function KitchenDisplay() {
  const { outlets, list, outlet, choose } = useOutletChoice("kitchen.outlet");
  const [station, setStation] = useState("");
  const canUpdate = useCan("kitchen.update_status");
  const width = usePaperWidth();
  const stations = useApiData<Page<Station>>(outlet ? `/stations/?outlet=${outlet.public_id}&page_size=100` : null);
  const settings = useApiData<OutletSettings>(outlet ? `/outlets/${outlet.public_id}/settings/` : null);
  const params: Record<string, string> = outlet ? { outlet: outlet.public_id } : {};
  if (station) params.station = station;
  const tickets = usePolling<Page<Ticket>>(outlet ? orderPaths.tickets(params) : null, POLL_MS);
  const [now, setNow] = useState(() => Date.now());
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(timer);
  }, []);

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  if (tickets.error && !tickets.data && !tickets.offline) return <ApiErrorState error={tickets.error} />;

  const amber = settings.data?.kot_age_amber_min ?? 10;
  const red = settings.data?.kot_age_red_min ?? 20;
  const shown = tickets.data?.results ?? [];

  async function advance(ticket: Ticket) {
    const step = nextStep(ticket);
    if (!step) return;
    setBusy(ticket.public_id);
    setMessage(null);
    try {
      await setTicketStatus(ticket.public_id, step.to);
    } catch (err) {
      if (!isApiError(err)) throw err;
      setMessage(err.code === "invalid_transition" ? `KOT ${ticket.kot_no}: ${err.message} The screen has been refreshed.` : err.message);
    } finally {
      setBusy(null);
      tickets.refresh();
    }
  }

  return (
    <>
      <Card className="mb-4">
        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,13rem),1fr))] items-end gap-3">
          <OutletPicker list={list} outlet={outlet} choose={choose} />
          <SelectField
            label="Station"
            value={station}
            onChange={(e) => setStation(e.target.value)}
            options={[{ value: "", label: "All stations" }, ...(stations.data?.results ?? []).filter((s) => s.is_active).map((s) => ({ value: s.public_id, label: s.name }))]}
          />
          <SelectField
            label="KOT paper"
            value={width}
            onChange={(e) => writePaperWidth(e.target.value === "58" ? "58" : "80")}
            options={[
              { value: "80", label: "80 mm" },
              { value: "58", label: "58 mm" },
            ]}
          />
          <p className="col-span-full text-sm text-muted" aria-live="polite">
            {shown.length} ticket{shown.length === 1 ? "" : "s"} on screen
            {tickets.lastUpdated ? ` · updated ${formatTime(new Date(tickets.lastUpdated))}` : ""}
          </p>
        </div>
      </Card>
      {tickets.offline && (
        <div className="mb-4">
          <Notice tone="warning">
            Connection lost. Showing the tickets from {tickets.lastUpdated ? formatTime(new Date(tickets.lastUpdated)) : "the last read"}; retrying every 5 seconds. Taps won&apos;t go through until it is back.
          </Notice>
        </div>
      )}
      {message && (
        <div className="mb-4">
          <Notice tone="warning">{message}</Notice>
        </div>
      )}
      {!tickets.data ? (
        <p className="text-muted">Loading tickets…</p>
      ) : shown.length === 0 ? (
        <Card>
          <EmptyState title="No tickets" description="New KOTs appear here a few seconds after a waiter sends them." />
        </Card>
      ) : (
        // As many columns as fit: one on a phone, two or three on a tablet, more on a kitchen TV.
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-4">
          {shown.map((ticket) => {
            const minutes = ageMinutes(ticket.created_at, now);
            const tone = ticket.status === "READY" ? "fresh" : ageTone(minutes, amber, red);
            const step = nextStep(ticket);
            const where = ticket.table_code ? `Table ${ticket.table_code}` : (TYPE_LABELS[ticket.order_type as keyof typeof TYPE_LABELS] ?? ticket.order_type);
            return (
              <li key={ticket.public_id} className={`flex min-w-0 flex-col rounded-card border-2 p-4 shadow-card ${AGE_STYLES[tone]}`}>
                <header className="mb-2 flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-lg font-bold">
                      {ticket.kind === "CANCEL" ? <span className="text-red">CANCEL · </span> : null}KOT {ticket.kot_no} · #{ticket.order_no ?? "-"}
                    </p>
                    <p className="font-semibold">
                      {where}
                      {ticket.customer_name ? ` · ${ticket.customer_name}` : ""}
                    </p>
                    <p className="text-xs text-muted">
                      {ticket.station_name} · {formatTime(ticket.created_at)}
                      {ticket.sent_by ? ` · ${ticket.sent_by}` : ""}
                    </p>
                  </div>
                  <div className="shrink-0 text-right">
                    <p className={`font-semibold whitespace-nowrap ${tone === "red" ? "text-red" : tone === "amber" ? "text-orange" : "text-muted"}`}>{ageLabel(minutes)}</p>
                    <p className={`mt-1 inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${STATUS_PILL[ticket.status] ?? "bg-paper text-muted"}`}>
                      {STATUS_LABEL[ticket.status] ?? ticket.status}
                    </p>
                  </div>
                </header>
                <ul className="mb-3 flex-1 space-y-1">
                  {ticket.lines.map((line, i) => (
                    <li key={i} className={line.cancelled ? "text-muted line-through" : ""}>
                      <span className="font-semibold">
                        {formatQty(line.quantity)} × {line.name}
                        {line.variant_name ? ` (${line.variant_name})` : ""}
                      </span>
                      {line.modifiers.length > 0 && <span className="block pl-4 text-sm">+ {line.modifiers.map((m) => m.name).join(", ")}</span>}
                      {line.notes && <span className="block pl-4 text-sm text-orange">» {line.notes}</span>}
                    </li>
                  ))}
                </ul>
                {ticket.order_notes && <p className="mb-3 rounded-input bg-paper px-2 py-1 text-sm">Note: {ticket.order_notes}</p>}
                <div className="flex items-center gap-2">
                  {canUpdate && step && (
                    <button
                      type="button"
                      disabled={busy === ticket.public_id || tickets.offline}
                      onClick={() => void advance(ticket)}
                      className={[
                        "flex-1 rounded-button px-4 py-3 text-base font-bold text-white disabled:opacity-60",
                        step.to === "READY" ? "bg-green hover:bg-green2" : step.to === "DONE" ? "bg-ink" : "bg-blue",
                      ].join(" ")}
                    >
                      {busy === ticket.public_id ? "…" : step.label}
                    </button>
                  )}
                  <PrintKotButton ticketId={ticket.public_id} label={ticket.printed_count ? "Reprint" : "Print"} onError={setMessage} />
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

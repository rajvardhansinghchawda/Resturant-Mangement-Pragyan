"use client";

import { useState } from "react";
import { ApprovalFields } from "@/components/orders/ApprovalFields";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { useCan } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { Panel } from "@/components/ui/Panel";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { isApiError } from "@/lib/api/errors";
import {
  MANAGE_DRAWERS,
  OWN_DRAWER,
  PAYMENT_METHOD_LABELS,
  addCashMovement,
  cashPaths,
  closeDrawer,
  moneyInput,
  openDrawer,
  type CashierSession,
  type CashMovementKind,
  type CurrentSession,
} from "@/lib/billing/api";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { formatDate, formatTime } from "@/lib/format/date";
import { newIdempotencyKey } from "@/lib/idempotency";
import { formatINR, parseMoney, toMoneyString } from "@/lib/money";
import type { Approval } from "@/lib/orders/api";

type Failure = { message: string; fields: Record<string, string[]> };

function failure(err: unknown): Failure {
  if (!isApiError(err)) throw err;
  return { message: err.message, fields: err.fieldErrors };
}

/** counted - expected as a money string ("-150.00" when short), or null until typed. */
export function varianceOf(expected: string, counted: string): string | null {
  const typed = moneyInput(counted);
  if (typed === null) return null;
  return toMoneyString(parseMoney(typed) - parseMoney(expected));
}

/** Whether a variance is past the outlet's limit, either way (§11). */
export function beyondLimit(variance: string, limit: string): boolean {
  const paise = parseMoney(variance);
  return (paise < 0n ? -paise : paise) > parseMoney(limit);
}

/**
 * Cash drawer (PRD §11, Sprint 4.5): open your drawer with a float, record petty cash
 * in and out, and close it by counting. The expected figure is the server's; a count
 * that differs by more than the outlet's limit needs a note and a manager.
 * Managers also see everyone else's open drawers and can close them.
 */
export function CashDrawer() {
  const { outlets, list, outlet, choose } = useOutletChoice("cash.outlet");
  const canOwn = useCan(OWN_DRAWER);
  const canManage = useCan(MANAGE_DRAWERS);
  const current = useApiData<CurrentSession>(outlet && canOwn ? cashPaths.current(outlet.public_id) : null);
  const others = useApiData<Page<CashierSession>>(
    outlet && canManage ? cashPaths.sessions({ outlet: outlet.public_id, status: "OPEN" }) : null,
  );
  const [openId, setOpenId] = useState<string | null>(null);

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;

  const reloadAll = () => {
    current.reload();
    others.reload();
  };
  const otherDrawers = (others.data?.results ?? []).filter((s) => !s.is_mine);

  return (
    <div className="grid gap-4">
      <Card>
        <div className="grid items-end gap-3 tablet:grid-cols-[220px_1fr]">
          <OutletPicker list={list} outlet={outlet} choose={choose} />
        </div>
      </Card>

      {canOwn && (
        <Card>
          <h2 className="mb-3 text-lg font-semibold">Your drawer</h2>
          {current.error && !current.data ? (
            <ApiErrorState error={current.error} />
          ) : !current.data ? (
            <p className="text-muted">Loading…</p>
          ) : current.data.session ? (
            <DrawerDetail key={current.data.session.public_id} session={current.data.session} onChanged={reloadAll} />
          ) : (
            <OpenDrawerForm outlet={outlet.public_id} onOpened={reloadAll} />
          )}
        </Card>
      )}

      {canManage && (
        <Card className="p-0">
          <h2 className="px-5 pt-5 text-lg font-semibold">Other open drawers</h2>
          {!others.data ? (
            <p className="p-5 text-muted">Loading…</p>
          ) : otherDrawers.length === 0 ? (
            <p className="p-5 text-muted">No one else has a drawer open here.</p>
          ) : (
            <ul className="divide-y divide-line">
              {otherDrawers.map((s) => (
                <li key={s.public_id}>
                  <button type="button" onClick={() => setOpenId(s.public_id)} className="grid w-full grid-cols-[1fr_auto] items-center gap-3 px-4 py-3 text-left hover:bg-paper tablet:px-5">
                    <span className="min-w-0">
                      <span className="block font-medium">{s.user_name}</span>
                      <span className="block text-xs text-muted">
                        Opened {formatDate(s.business_date)} {formatTime(s.opened_at)}
                      </span>
                    </span>
                    <span className="font-semibold">expected {formatINR(s.expected_cash)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      <Panel title="Drawer" open={openId !== null} onClose={() => setOpenId(null)}>
        {openId && <OtherDrawer id={openId} onChanged={reloadAll} />}
      </Panel>
    </div>
  );
}

function OtherDrawer({ id, onChanged }: { id: string; onChanged: () => void }) {
  const loaded = useApiData<CashierSession>(cashPaths.session(id));
  if (loaded.error && !loaded.data) return <ApiErrorState error={loaded.error} />;
  if (!loaded.data) return <p className="text-muted">Loading…</p>;
  return (
    <DrawerDetail
      session={loaded.data}
      onChanged={() => {
        loaded.reload();
        onChanged();
      }}
    />
  );
}

export function OpenDrawerForm({ outlet, onOpened }: { outlet: string; onOpened: (session: CashierSession) => void }) {
  const [float, setFloat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const [key] = useState(newIdempotencyKey);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const opening = moneyInput(float || "0");
    if (opening === null) {
      setError({ message: "Enter the cash in the drawer, like 2000 or 2000.50.", fields: {} });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onOpened(await openDrawer({ outlet, opening_cash: opening }, key));
    } catch (err) {
      setError(failure(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="grid gap-3" onSubmit={(e) => void submit(e)}>
      <p className="text-muted">Count the float in the drawer before the first payment of your shift.</p>
      <TextField
        label="Opening cash"
        inputMode="decimal"
        value={float}
        placeholder="0.00"
        errors={error?.fields.opening_cash}
        onChange={(e) => setFloat(e.target.value)}
      />
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" busy={busy} busyLabel="Opening…">
        Open drawer
      </Button>
    </form>
  );
}

export function DrawerDetail({ session, onChanged }: { session: CashierSession; onChanged: () => void }) {
  const [shown, setShown] = useState(session);
  const s = shown.version >= session.version ? shown : session;
  const t = s.totals;
  const open = s.status === "OPEN";

  return (
    <div className="grid gap-4">
      <div className="flex items-start justify-between gap-2">
        <p className="text-muted">
          {s.user_name} · {s.outlet_name} · business date {formatDate(s.business_date)} · opened {formatTime(s.opened_at)}
        </p>
        <Badge tone={open ? "good" : "neutral"}>{open ? "Open" : "Closed"}</Badge>
      </div>
      <dl className="grid grid-cols-[1fr_auto] gap-1 text-sm" aria-label="Drawer totals">
        <dt>Opening cash</dt>
        <dd className="text-right">{formatINR(t.opening_cash)}</dd>
        <dt>Cash taken</dt>
        <dd className="text-right">{formatINR(t.cash_payments)}</dd>
        <dt>Cash refunded</dt>
        <dd className="text-right">− {formatINR(t.cash_refunds)}</dd>
        <dt>Paid in</dt>
        <dd className="text-right">{formatINR(t.pay_ins)}</dd>
        <dt>Paid out</dt>
        <dd className="text-right">− {formatINR(t.pay_outs)}</dd>
        <dt className="font-semibold">Expected in the drawer</dt>
        <dd className="text-right font-semibold" data-testid="expected-cash">
          {formatINR(t.expected_cash)}
        </dd>
      </dl>
      {t.by_method.length > 0 && (
        <section aria-label="By payment method">
          <h3 className="mb-1 font-semibold">By method ({t.payment_count} payments)</h3>
          <ul className="grid gap-1 text-sm">
            {t.by_method.map((m) => (
              <li key={m.method} className="flex justify-between">
                <span>{PAYMENT_METHOD_LABELS[m.method]}</span>
                <span>
                  {formatINR(m.net)}
                  {m.refunds !== "0.00" ? ` (refunds ${formatINR(m.refunds)})` : ""}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {s.movements.length > 0 && (
        <section aria-label="Pay ins and outs">
          <h3 className="mb-1 font-semibold">Pay ins and outs</h3>
          <ul className="grid gap-1 text-sm">
            {s.movements.map((m) => (
              <li key={m.public_id} className="flex justify-between gap-2">
                <span>
                  {m.kind === "PAY_IN" ? "In" : "Out"} · {m.reason} · {formatTime(m.created_at)}
                </span>
                <span>{formatINR(m.amount)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {open ? (
        <>
          <MovementForm
            session={s}
            onDone={(next) => {
              setShown(next);
              onChanged();
            }}
          />
          <CloseDrawerForm
            session={s}
            onClosed={(next) => {
              setShown(next);
              onChanged();
            }}
          />
        </>
      ) : (
        <dl className="grid grid-cols-[1fr_auto] gap-1 border-t border-line pt-2 text-sm">
          <dt>Counted</dt>
          <dd className="text-right">{s.counted_cash ? formatINR(s.counted_cash) : "—"}</dd>
          <dt className="font-semibold">Difference</dt>
          <dd className={["text-right font-semibold", s.variance?.startsWith("-") ? "text-red" : ""].join(" ")}>
            {s.variance ? formatINR(s.variance) : "—"}
          </dd>
          {s.notes && (
            <>
              <dt>Notes</dt>
              <dd className="text-right">{s.notes}</dd>
            </>
          )}
        </dl>
      )}
    </div>
  );
}

function MovementForm({ session, onDone }: { session: CashierSession; onDone: (s: CashierSession) => void }) {
  const [kind, setKind] = useState<CashMovementKind>("PAY_OUT");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const [key, setKey] = useState(newIdempotencyKey);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const value = moneyInput(amount);
    if (value === null || parseMoney(value) <= 0n) {
      setError({ message: "Enter an amount above zero.", fields: {} });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const next = await addCashMovement(session.public_id, { kind, amount: value, reason: reason.trim() }, key);
      setAmount("");
      setReason("");
      setKey(newIdempotencyKey());
      onDone(next);
    } catch (err) {
      setError(failure(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="grid gap-3 rounded-card border border-line p-4" onSubmit={(e) => void submit(e)} aria-label="Pay in or out">
      <h3 className="font-semibold">Pay in / pay out</h3>
      <div className="grid gap-3 tablet:grid-cols-2">
        <SelectField
          label="Kind"
          value={kind}
          onChange={(e) => setKind(e.target.value as CashMovementKind)}
          options={[
            { value: "PAY_OUT", label: "Pay out (cash taken out)" },
            { value: "PAY_IN", label: "Pay in (cash added)" },
          ]}
        />
        <TextField label="Amount" inputMode="decimal" value={amount} errors={error?.fields.amount} onChange={(e) => setAmount(e.target.value)} />
      </div>
      <TextField label="Reason" value={reason} maxLength={200} placeholder="Milk, change from bank…" errors={error?.fields.reason} onChange={(e) => setReason(e.target.value)} />
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" variant="secondary" busy={busy} disabled={!reason.trim()}>
        Record
      </Button>
    </form>
  );
}

export function CloseDrawerForm({ session, onClosed }: { session: CashierSession; onClosed: (s: CashierSession) => void }) {
  const canManage = useCan(MANAGE_DRAWERS);
  const [counted, setCounted] = useState("");
  const [notes, setNotes] = useState("");
  const [approval, setApproval] = useState<Approval>({ approver_id: "", pin: "" });
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const [key] = useState(newIdempotencyKey);

  const variance = varianceOf(session.expected_cash, counted);
  const big = variance !== null && beyondLimit(variance, session.variance_limit);
  const needsPin = big && (!canManage || asked);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const value = moneyInput(counted);
    if (value === null) {
      setError({ message: "Enter the cash you counted, like 1120 or 1120.50.", fields: {} });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onClosed(
        await closeDrawer(
          session.public_id,
          { counted_cash: value, notes: notes.trim(), ...(needsPin && approval.pin ? { approval } : {}) },
          key,
        ),
      );
    } catch (err) {
      const f = failure(err);
      if (isApiError(err) && err.code === "approval_required") setAsked(true);
      setError(f);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="grid gap-3 rounded-card border border-line p-4" onSubmit={(e) => void submit(e)} aria-label="Close drawer">
      <h3 className="font-semibold">Close drawer</h3>
      <TextField
        label="Cash counted"
        inputMode="decimal"
        value={counted}
        placeholder={session.expected_cash}
        errors={error?.fields.counted_cash}
        onChange={(e) => setCounted(e.target.value)}
      />
      {variance !== null && (
        <p
          data-testid="variance"
          className={["rounded-input px-3 py-2 font-semibold", variance.startsWith("-") ? "bg-red-bg text-red" : variance === "0.00" ? "bg-mint text-green" : "bg-orange-bg text-orange"].join(" ")}
        >
          {variance === "0.00"
            ? "Matches the expected cash."
            : variance.startsWith("-")
              ? `Short by ${formatINR(variance.slice(1))}`
              : `Over by ${formatINR(variance)}`}
        </p>
      )}
      {big && <Notice tone="warning">More than {formatINR(session.variance_limit)} off: write what happened{canManage ? "" : " and ask a manager to approve"}.</Notice>}
      <TextField label={big ? "Notes (required)" : "Notes"} value={notes} maxLength={500} errors={error?.fields.notes} onChange={(e) => setNotes(e.target.value)} />
      {needsPin && <ApprovalFields permission={MANAGE_DRAWERS} outlet={session.outlet} value={approval} onChange={setApproval} errors={error?.fields.pin} />}
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" variant="danger" busy={busy} busyLabel="Closing…" disabled={variance === null || (big && !notes.trim())}>
        Close drawer
      </Button>
    </form>
  );
}

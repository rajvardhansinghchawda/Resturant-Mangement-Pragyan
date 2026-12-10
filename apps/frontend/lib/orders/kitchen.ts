/**
 * Kitchen display rules (build plan §9.5, PRD KDS).
 *
 * - A tap moves a ticket one step: NEW -> PREPARING -> READY -> DONE ("bump").
 *   CANCEL slips have one step: acknowledge (DONE).
 * - Age colours come from the outlet settings: amber after `kot_age_amber_min`, red after
 *   `kot_age_red_min` (defaults 10 and 20).
 */
import type { Ticket } from "./api";

export type NextStep = { to: "PREPARING" | "READY" | "DONE"; label: string };

export function nextStep(ticket: Pick<Ticket, "kind" | "status">): NextStep | null {
  if (ticket.kind === "CANCEL") return ticket.status === "DONE" ? null : { to: "DONE", label: "Seen" };
  switch (ticket.status) {
    case "NEW":
      return { to: "PREPARING", label: "Start" };
    case "PREPARING":
      return { to: "READY", label: "Ready" };
    case "READY":
      return { to: "DONE", label: "Bump" };
    default:
      return null;
  }
}

export type AgeTone = "fresh" | "amber" | "red";

export function ageMinutes(createdAt: string, now: number): number {
  return Math.max(0, Math.floor((now - new Date(createdAt).getTime()) / 60_000));
}

export function ageTone(minutes: number, amber = 10, red = 20): AgeTone {
  if (minutes >= red) return "red";
  if (minutes >= amber) return "amber";
  return "fresh";
}

/** "7 min", "1 h 05 min" */
export function ageLabel(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}

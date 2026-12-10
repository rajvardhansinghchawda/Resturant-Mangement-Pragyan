/**
 * Tenant branding shown in the app shell.
 *
 * The restaurant name, initial, subtitle and accent MUST come from the tenant
 * (GET /api/v1/tenant/context), never from constants (PRD §5.5). `DEFAULT_BRANDING` is
 * only what shows before that answer arrives, or on a host with no tenant.
 */
import type { components } from "@/lib/api/schema";

export type Branding = {
  name: string;
  initial: string;
  subtitle: string;
  accentColor: string | null;
  timeZone: string;
};

export const DEFAULT_BRANDING: Branding = {
  name: "Restaurant OS",
  initial: "R",
  subtitle: "",
  accentColor: null,
  timeZone: "Asia/Kolkata",
};

/** API (snake_case) -> UI (camelCase). */
export function brandingFromApi(api: components["schemas"]["Branding"]): Branding {
  return {
    name: api.name,
    initial: api.initial,
    subtitle: api.subtitle,
    accentColor: api.accent_color,
    timeZone: api.time_zone,
  };
}

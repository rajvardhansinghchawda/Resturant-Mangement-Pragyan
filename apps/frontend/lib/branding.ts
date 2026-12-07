/**
 * Tenant branding shown in the app shell.
 *
 * The restaurant name, initial, subtitle and accent MUST come from tenant settings
 * (RestaurantProfile via /api/v1/tenant/context, Sprint 1), never from constants
 * (PRD §5.5). Until that endpoint exists the shell uses this neutral default.
 */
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

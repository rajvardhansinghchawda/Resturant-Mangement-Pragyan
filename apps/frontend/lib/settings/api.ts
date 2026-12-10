/**
 * Restaurant set-up calls (build plan Sprint 2, tasks 2.1-2.4). Types come from the
 * generated OpenAPI schema; pages never build URLs by hand.
 *
 * Edits send back the `version` they loaded; a 409 `concurrent_update` means someone
 * else saved first (the form says so and reloads).
 */
import { apiFetch } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Profile = S["Profile"];
export type ProfileUpdate = S["PatchedProfileUpdateRequest"];
export type Outlet = S["Outlet"];
export type OutletUpdate = S["PatchedOutletUpdateRequest"];
export type OutletUpdateResult = S["OutletUpdateResult"];
export type OutletSettings = S["OutletSettings"];
export type OutletSettingsUpdate = S["PatchedOutletSettingsUpdateRequest"];
export type Area = S["Area"];
export type Table = S["Table"];
export type Station = S["Station"];
export type TaxConfiguration = S["TaxConfiguration"];
export type TaxCategory = S["TaxCategory"];
export type TaxRate = S["TaxRate"];
export type InvoiceSeries = S["InvoiceSeries"];
export type GoLive = S["GoLive"];
export type GoLiveCheck = S["GoLiveCheck"];
export type RegistrationType = TaxConfiguration["registration_type"];

export const settingsPaths = {
  profile: "/settings/profile/",
  goLive: "/settings/go-live/",
  outlets: "/outlets/?include_inactive=true&page_size=100",
  outletSettings: (outlet: string) => `/outlets/${outlet}/settings/`,
  areas: (outlet: string) => `/areas/?outlet=${outlet}&page_size=100`,
  tables: (outlet: string) => `/tables/?outlet=${outlet}&page_size=100`,
  stations: (outlet: string) => `/stations/?outlet=${outlet}&page_size=100`,
  taxConfigurations: "/settings/tax-configurations/?page_size=100",
  taxCategories: "/settings/tax-categories/?include_inactive=true&page_size=100",
  invoiceSeries: "/settings/invoice-series/?page_size=100",
};

export const updateProfile = (body: ProfileUpdate & { version: number }) =>
  apiFetch<Profile>("/settings/profile/", { method: "PATCH", body });

export const setTaxVerified = (verified: boolean) =>
  apiFetch<Profile>("/settings/tax-verification", { method: "POST", body: { verified } });

export const createOutlet = (body: { code: string; name: string } & Partial<OutletUpdate>) =>
  apiFetch<Outlet>("/outlets/", { method: "POST", body });

export const updateOutlet = (id: string, body: OutletUpdate & { version: number }) =>
  apiFetch<OutletUpdateResult>(`/outlets/${id}/`, { method: "PATCH", body });

export const updateOutletSettings = (outlet: string, body: OutletSettingsUpdate & { version: number }) =>
  apiFetch<OutletSettings>(`/outlets/${outlet}/settings/`, { method: "PATCH", body });

type Child = "areas" | "tables" | "stations";
export const createChild = <T>(kind: Child, body: Record<string, unknown>) =>
  apiFetch<T>(`/${kind}/`, { method: "POST", body });
export const updateChild = <T>(kind: Child, id: string, body: Record<string, unknown> & { version: number }) =>
  apiFetch<T>(`/${kind}/${id}/`, { method: "PATCH", body });

export const createTaxConfiguration = (body: {
  outlet?: string | null;
  registration_type: RegistrationType;
  prices_include_tax: boolean;
  effective_from: string;
  effective_to?: string | null;
  close_previous?: boolean;
}) => apiFetch<TaxConfiguration>("/settings/tax-configurations/", { method: "POST", body });

export const createTaxCategory = (body: { name: string; hsn_sac?: string; description?: string }) =>
  apiFetch<TaxCategory>("/settings/tax-categories/", { method: "POST", body });

export const updateTaxCategory = (id: string, body: S["PatchedTaxCategoryUpdateRequest"] & { version: number }) =>
  apiFetch<TaxCategory>(`/settings/tax-categories/${id}/`, { method: "PATCH", body });

export const createTaxRate = (category: string, body: S["TaxRateCreateRequest"]) =>
  apiFetch<TaxRate>(`/settings/tax-categories/${category}/rates/`, { method: "POST", body });

export const updateSeriesPrefix = (id: string, prefix: string, version: number) =>
  apiFetch<InvoiceSeries>(`/settings/invoice-series/${id}/`, {
    method: "PATCH",
    body: { prefix, version },
  });

/** Plain-language names for the go-live check codes and where to fix each one. */
export const GO_LIVE_LINKS: Record<string, string> = {
  business_details: "/settings/profile",
  gstin: "/settings/profile",
  fssai: "/settings/profile",
  no_placeholders: "/settings/profile",
  tax_verified: "/settings/tax",
  invoice_series: "/settings/invoices",
  menu: "/menu",
  stations: "/settings/floor",
  tables: "/settings/floor",
};

export const REGISTRATION_LABELS: Record<RegistrationType, string> = {
  REGULAR: "Regular GST (tax invoice)",
  COMPOSITION: "Composition (bill of supply, no GST charged)",
  UNREGISTERED: "Not registered for GST",
};

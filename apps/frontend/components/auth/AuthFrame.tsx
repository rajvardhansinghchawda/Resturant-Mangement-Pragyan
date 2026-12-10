"use client";

import { useEffect, useState, type ReactNode } from "react";
import { fetchTenantContext } from "@/lib/auth/api";
import { brandingFromApi, DEFAULT_BRANDING, type Branding } from "@/lib/branding";

/**
 * Centered card for the sign-in pages, headed with the restaurant this hostname belongs
 * to ("Sign in to Desi Rasoi"), so staff can see they are on the right restaurant before
 * typing a password. On a host with no restaurant it falls back to the product name.
 */
export function AuthFrame({ title, children }: { title: string; children: ReactNode }) {
  const [branding, setBranding] = useState<Branding>(DEFAULT_BRANDING);

  useEffect(() => {
    let live = true;
    fetchTenantContext()
      .then((ctx) => {
        if (live) setBranding(brandingFromApi(ctx.branding));
      })
      .catch(() => {}); // no tenant here (or offline): keep the default
    return () => {
      live = false;
    };
  }, []);

  return (
    <main className="grid min-h-dvh place-items-center bg-paper p-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center justify-center gap-3">
          <span
            aria-hidden="true"
            className="grid size-11 place-items-center rounded-button bg-sidebar text-lg font-bold text-lime"
          >
            {branding.initial}
          </span>
          <div>
            <p className="text-lg leading-tight font-semibold">{branding.name}</p>
            {branding.subtitle && <p className="text-xs text-muted">{branding.subtitle}</p>}
          </div>
        </div>
        <div className="rounded-card border border-line bg-white p-6 shadow-card">
          <h1 className="mb-5 text-lg font-semibold">{title}</h1>
          {children}
        </div>
      </div>
    </main>
  );
}

"use client";

import { useState, type ReactNode } from "react";
import type { Branding } from "@/lib/branding";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";

/**
 * Two-column shell (PRD §5.1): 248 px sidebar + main area with a sticky 76 px top bar.
 * ≤ 1050 px: sidebar narrows to 210 px. ≤ 760 px: sidebar becomes an off-canvas drawer.
 */
export function AppShell({ branding, children }: { branding: Branding; children: ReactNode }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const accentStyle = branding.accentColor
    ? ({ "--tenant-accent": branding.accentColor } as React.CSSProperties)
    : undefined;

  return (
    <div className="min-h-screen tablet:grid tablet:grid-cols-[210px_1fr] desktop:grid-cols-[248px_1fr]" style={accentStyle}>
      <Sidebar branding={branding} open={drawerOpen} onNavigate={() => setDrawerOpen(false)} />
      {drawerOpen && (
        <button
          type="button"
          aria-label="Close menu"
          className="fixed inset-0 z-30 bg-ink/40 tablet:hidden"
          onClick={() => setDrawerOpen(false)}
        />
      )}
      <div className="flex min-w-0 flex-col">
        <Topbar branding={branding} onOpenMenu={() => setDrawerOpen(true)} />
        <main id="main" className="flex-1 p-4 tablet:p-6">
          {children}
        </main>
      </div>
    </div>
  );
}

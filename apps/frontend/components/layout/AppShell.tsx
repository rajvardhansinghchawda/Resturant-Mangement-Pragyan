"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { PermissionSet } from "@/lib/auth/permissions";
import type { Branding } from "@/lib/branding";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import type { ShellUser } from "./UserMenu";

/**
 * Two-column shell (PRD §5.1): 248 px sidebar + main area with a sticky top bar.
 * 1000–1050 px: sidebar narrows to 210 px. < 1000 px (phones, iPads held upright): the
 * sidebar becomes an off-canvas drawer and the page gets the full width.
 *
 * Pure presentation: branding, permissions and the user come in as props (from
 * TenantShell, which reads the session), so this renders the same in tests.
 */
export function AppShell({
  branding,
  permissions,
  user,
  onLogout,
  children,
}: {
  branding: Branding;
  permissions: PermissionSet;
  user: ShellUser;
  onLogout: () => void;
  children: ReactNode;
}) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const menuBtnRef = useRef<HTMLButtonElement>(null);
  const accentStyle = branding.accentColor
    ? ({ "--tenant-accent": branding.accentColor } as React.CSSProperties)
    : undefined;

  useEffect(() => {
    if (!drawerOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setDrawerOpen(false);
        menuBtnRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    // The page behind an open drawer doesn't scroll (phones scroll it under the finger).
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = overflow;
    };
  }, [drawerOpen]);

  const closeDrawer = () => {
    setDrawerOpen(false);
    menuBtnRef.current?.focus();
  };

  return (
    <div className="min-h-dvh nav:grid nav:grid-cols-[210px_1fr] desktop:grid-cols-[248px_1fr]" style={accentStyle}>
      <Sidebar
        branding={branding}
        permissions={permissions}
        open={drawerOpen}
        onNavigate={() => setDrawerOpen(false)}
        onClose={closeDrawer}
      />
      {drawerOpen && (
        <button
          type="button"
          aria-label="Close menu"
          className="fixed inset-0 z-30 bg-ink/40 nav:hidden"
          onClick={closeDrawer}
        />
      )}
      <div className="flex min-w-0 flex-col">
        <Topbar
          branding={branding}
          user={user}
          onLogout={onLogout}
          drawerOpen={drawerOpen}
          menuButtonRef={menuBtnRef}
          onOpenMenu={() => setDrawerOpen(true)}
        />
        <main id="main" className="mx-auto w-full max-w-[1600px] flex-1 px-3 py-4 pb-[max(1rem,env(safe-area-inset-bottom))] tablet:p-6">
          {children}
        </main>
      </div>
    </div>
  );
}

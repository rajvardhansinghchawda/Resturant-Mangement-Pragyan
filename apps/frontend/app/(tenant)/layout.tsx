import { TenantShell } from "@/components/layout/TenantShell";
import { SessionProvider } from "@/components/session/SessionProvider";

/**
 * Every page in this group needs a signed-in member of the restaurant on this hostname.
 * SessionProvider loads /tenant/context and /auth/me in the browser and sends anyone
 * else to /login; TenantShell then draws the branded, permission-aware app shell.
 */
export default function TenantLayout({ children }: LayoutProps<"/">) {
  return (
    <SessionProvider>
      <TenantShell>{children}</TenantShell>
    </SessionProvider>
  );
}

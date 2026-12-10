"use client";

import type { ReactNode } from "react";
import { Forbidden } from "@/components/ui/Forbidden";
import { useCan } from "./SessionProvider";

/**
 * Show `children` only to users holding at least one of `anyOf`; others see the 403
 * state. Use it around a whole page or a section. It saves a pointless request, but it
 * is not the security check: the API answers 403 on its own.
 */
export function RequirePermission({ anyOf, children }: { anyOf: string[]; children: ReactNode }) {
  return useCan(...anyOf) ? <>{children}</> : <Forbidden />;
}

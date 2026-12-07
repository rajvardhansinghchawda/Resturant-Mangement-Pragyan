"use client";

import { formatDate } from "@/lib/format/date";

/** Today's date in the outlet time zone. Renders at request time inside <Suspense>. */
export function DateChip({ timeZone }: { timeZone: string }) {
  const today = formatDate(new Date(), timeZone);
  return (
    <span className="hidden rounded-full border border-line bg-white px-3 py-1.5 text-xs font-medium tablet:inline">
      {today}
    </span>
  );
}

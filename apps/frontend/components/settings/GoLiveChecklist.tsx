"use client";

import Link from "next/link";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { useApiData } from "@/lib/data/useApiData";
import { GO_LIVE_LINKS, settingsPaths, type GoLive } from "@/lib/settings/api";

/**
 * PRD SET-09 / build plan §15: what is still missing before the restaurant takes real
 * orders. Required checks block go-live; advisory ones (tables) don't.
 */
export function GoLiveChecklist() {
  const { data, error } = useApiData<GoLive>(settingsPaths.goLive);
  if (error) return <ApiErrorState error={error} />;
  if (!data) return <p className="text-muted">Loading checklist…</p>;
  return <GoLiveView data={data} />;
}

export function GoLiveView({ data }: { data: GoLive }) {
  const pending = data.checks.filter((c) => c.required && !c.ok).length;
  return (
    <PageSection
      title="Go-live checklist"
      description="Everything here should be green before the restaurant takes its first real order."
    >
      <div className="mb-4">
        {data.ready ? (
          <Notice tone="success">Ready to go live. Every required item is done.</Notice>
        ) : (
          <Notice tone="warning">
            {pending} required item{pending === 1 ? "" : "s"} still to do. Bills can&apos;t be trusted until
            these are fixed.
          </Notice>
        )}
      </div>
      <ul className="divide-y divide-line">
        {data.checks.map((check) => (
          <li key={check.code} className="flex flex-wrap items-center justify-between gap-3 py-3">
            <div className="min-w-0">
              <p className="font-medium">
                <span aria-hidden="true" className={check.ok ? "text-green" : check.required ? "text-red" : "text-orange"}>
                  {check.ok ? "✓" : "•"}
                </span>{" "}
                {check.label}
              </p>
              {check.detail && <p className="text-xs text-muted">{check.detail}</p>}
            </div>
            <div className="flex items-center gap-3">
              {check.ok ? (
                <Badge tone="good">Done</Badge>
              ) : check.required ? (
                <Badge tone="bad">Required</Badge>
              ) : (
                <Badge tone="warn">Recommended</Badge>
              )}
              {!check.ok && GO_LIVE_LINKS[check.code] !== undefined && (
                <Link href={GO_LIVE_LINKS[check.code] ?? "/settings"} className="inline-flex min-h-(--target-size) items-center px-2 font-medium text-green hover:underline">
                  Fix
                </Link>
              )}
            </div>
          </li>
        ))}
      </ul>
    </PageSection>
  );
}

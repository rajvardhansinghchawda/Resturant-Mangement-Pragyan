import { EmptyState } from "@/components/ui/EmptyState";
import { formatCell, type Report } from "@/lib/reports/api";

const NUMERIC = new Set(["money", "qty", "int"]);

/** Any report as a table: the server says what the columns are. */
export function ReportTable({ report }: { report: Report }) {
  if (report.rows.length === 0) {
    return <EmptyState title="Nothing to show" description="There is no data for these dates at this outlet." />;
  }
  const align = (kind: string) => (NUMERIC.has(kind) ? "text-right tabular-nums" : "text-left");
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px]">
        <thead className="text-xs text-muted">
          <tr className="border-b border-line">
            {report.columns.map((c) => (
              <th key={c.key} scope="col" className={`px-4 py-2 font-medium ${align(c.kind)}`}>
                {c.label}
                {c.basis === "CALCULATED" && <span title="Worked out from the records"> (calculated)</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {report.rows.map((row, i) => (
            <tr key={i} className="align-top">
              {report.columns.map((c) => (
                <td key={c.key} className={`px-4 py-2.5 text-sm ${align(c.kind)}`}>
                  {formatCell(row[c.key], c.kind)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
        {report.totals && (
          <tfoot>
            <tr className="border-t-2 border-line font-semibold">
              {report.columns.map((c, i) => {
                const total = report.totals?.[c.key];
                return (
                  <td key={c.key} className={`px-4 py-2.5 text-sm ${align(c.kind)}`}>
                    {total !== undefined ? formatCell(total, c.kind) : i === 0 ? "Total" : ""}
                  </td>
                );
              })}
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}

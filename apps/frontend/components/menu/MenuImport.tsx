"use client";

import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { Toggle } from "@/components/ui/Toggle";
import { isApiError } from "@/lib/api/errors";
import { IMPORT_TEMPLATE, importMenu, importProblems, type ImportProblem, type ImportResult } from "@/lib/menu/api";

const TEMPLATE_HREF = `data:text/csv;charset=utf-8,${encodeURIComponent("\ufeff" + IMPORT_TEMPLATE)}`;

/**
 * PRD MENU-09 / build plan task 2.6: load the menu from a spreadsheet. All or nothing:
 * if any line has a problem, nothing is saved and every problem is listed by line.
 */
export function MenuImport() {
  const [file, setFile] = useState<File | null>(null);
  const [checkOnly, setCheckOnly] = useState(true);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [failure, setFailure] = useState<{ message: string; problems: ImportProblem[]; total: number } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    setBusy(true);
    setResult(null);
    setFailure(null);
    try {
      setResult(await importMenu(file, checkOnly));
    } catch (err) {
      if (!isApiError(err)) throw err;
      const problems = importProblems(err.details);
      const total = typeof err.details["error_count"] === "number" ? (err.details["error_count"] as number) : problems.length;
      setFailure({ message: err.message, problems, total });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageSection
        title="Import the menu from a CSV file"
        description="Items are matched by short code: a known code updates the item, a new code adds one. Categories are created if needed; tax categories must already exist."
      >
        <form onSubmit={submit} className="space-y-4">
          <p>
            <a href={TEMPLATE_HREF} download="menu-template.csv" className="inline-flex min-h-(--target-size) items-center font-medium text-green hover:underline">
              Download the template
            </a>{" "}
            <span className="text-muted">
              · Save from Excel as “CSV UTF-8” so Hindi names survive. Variants are written “Half:150; Full:220”.
            </span>
          </p>
          <div>
            <label htmlFor="menu-file" className="mb-1 block font-medium">
              CSV file
            </label>
            <input
              id="menu-file"
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setResult(null);
                setFailure(null);
              }}
              className="block w-full rounded-input border border-field bg-white px-3 py-2"
            />
          </div>
          <Toggle label="Check only (don't save yet)" checked={checkOnly} onChange={setCheckOnly} hint="Run a check first, then untick this to import." />
          <Button type="submit" block={false} busy={busy} busyLabel={checkOnly ? "Checking…" : "Importing…"} disabled={!file}>
            {checkOnly ? "Check file" : "Import"}
          </Button>
        </form>
      </PageSection>
      {result && <ImportSummary result={result} />}
      {failure && <ImportErrors {...failure} />}
    </>
  );
}

export function ImportSummary({ result }: { result: ImportResult }) {
  return (
    <div className="mb-5 space-y-3">
      <Notice tone="success">
        {result.dry_run ? "The file is fine. Nothing has been saved yet: " : "Imported: "}
        {result.created} new, {result.updated} updated, {result.unchanged} unchanged
        {result.categories_created.length > 0 && ` · new categories: ${result.categories_created.join(", ")}`}.
        {result.dry_run && " Untick “Check only” and import to save."}
      </Notice>
      {result.warnings.map((w) => (
        <Notice key={w} tone="warning">
          {w}
        </Notice>
      ))}
    </div>
  );
}

export function ImportErrors({ message, problems, total }: { message: string; problems: ImportProblem[]; total: number }) {
  return (
    <PageSection title="Nothing was imported" description={message}>
      {problems.length > 0 && (
        <div tabIndex={0} role="region" aria-labelledby="import-problems-caption" className="responsive-table-wrap">
          <table className="w-full text-left">
            <caption id="import-problems-caption" className="sr-only">Problems in the file</caption>
            <thead className="border-b border-line text-xs text-muted uppercase">
              <tr>
                <th scope="col" className="py-2 pr-4 font-medium">Line</th>
                <th scope="col" className="py-2 pr-4 font-medium">Column</th>
                <th scope="col" className="py-2 font-medium">Problem</th>
              </tr>
            </thead>
            <tbody>
              {problems.map((p) => (
                <tr key={`${p.line}:${p.column}:${p.message}`} className="border-b border-line last:border-0">
                  <td className="py-2 pr-4 tabular-nums">{p.line}</td>
                  <td className="py-2 pr-4 font-mono text-xs">{p.column}</td>
                  <td className="py-2">{p.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {total > problems.length && <p className="mt-2 text-xs text-muted">Showing the first {problems.length} of {total} problems.</p>}
        </div>
      )}
    </PageSection>
  );
}

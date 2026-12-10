"use client";
/**
 * Run a save and keep what the form needs to show: busy flag, field errors, a general
 * message, and success. A 409 `concurrent_update` (someone else saved first) is turned
 * into a plain sentence; the caller reloads.
 *
 *     const save = useSave();
 *     await save.run(() => updateProfile(...), { success: "Saved." });
 *     <TextField errors={save.fieldErrors.gstin} />
 */
import { useCallback, useState } from "react";
import { isApiError } from "@/lib/api/errors";

export type RunOptions = {
  success?: string;
  /** Called on 409 concurrent_update, usually to reload the latest version. */
  onConflict?: () => void;
};

export type SaveState = {
  busy: boolean;
  message: string | null;
  tone: "success" | "error" | "warning";
  fieldErrors: Record<string, string[]>;
  run: <T>(fn: () => Promise<T>, opts?: RunOptions) => Promise<T | undefined>;
  clear: () => void;
};

export function useSave(): SaveState {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [tone, setTone] = useState<SaveState["tone"]>("success");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const clear = useCallback(() => {
    setMessage(null);
    setFieldErrors({});
  }, []);

  const run = useCallback(async <T,>(fn: () => Promise<T>, opts: RunOptions = {}) => {
    setBusy(true);
    setMessage(null);
    setFieldErrors({});
    try {
      const result = await fn();
      if (opts.success) {
        setTone("success");
        setMessage(opts.success);
      }
      return result;
    } catch (err) {
      if (!isApiError(err)) throw err;
      setTone(err.code === "concurrent_update" ? "warning" : "error");
      setFieldErrors(err.fieldErrors);
      if (err.code === "concurrent_update") opts.onConflict?.();
      setMessage(
        err.code === "concurrent_update"
          ? "Someone else saved this while you were editing. The latest version has been loaded; check it and save again."
          : err.message,
      );
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);

  return { busy, message, tone, fieldErrors, run, clear };
}

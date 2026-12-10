import type { ApiError } from "@/lib/api/errors";

/** The form-level error line. Field errors are shown next to their fields instead. */
export function FormError({ error }: { error: ApiError | null }) {
  if (!error) return null;
  const onlyFieldErrors = error.code === "validation_error" && Object.keys(error.fieldErrors).length > 0;
  if (onlyFieldErrors) return null;
  return (
    <p role="alert" className="rounded-input bg-red-bg px-3 py-2 text-red">
      {error.message}
    </p>
  );
}

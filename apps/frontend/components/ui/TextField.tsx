import { useId, type InputHTMLAttributes } from "react";

/** Labelled input with its field errors underneath (PRD §17.4: say what to fix). */
export function TextField({
  label,
  errors = [],
  hint,
  ...input
}: { label: string; errors?: string[]; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  const describedBy = errors.length ? `${id}-errors` : hint ? `${id}-hint` : undefined;
  return (
    <div>
      <label htmlFor={id} className="mb-1 block font-medium">
        {label}
      </label>
      <input
        id={id}
        aria-invalid={errors.length > 0 || undefined}
        aria-describedby={describedBy}
        className={[
          "w-full rounded-input border bg-white px-3 py-2.5 outline-none focus:border-green2 focus:ring-3 focus:ring-green2/20",
          errors.length ? "border-red" : "border-field",
        ].join(" ")}
        {...input}
      />
      {hint && !errors.length && (
        <p id={`${id}-hint`} className="mt-1 text-xs text-muted">
          {hint}
        </p>
      )}
      {errors.length > 0 && (
        <ul id={`${id}-errors`} className="mt-1 text-xs text-red">
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

import { useId, type SelectHTMLAttributes } from "react";

/** Labelled <select> with field errors underneath, styled like TextField. */
export function SelectField({
  label,
  errors = [],
  hint,
  options,
  ...select
}: {
  label: string;
  errors?: string[];
  hint?: string;
  options: ReadonlyArray<{ value: string; label: string }>;
} & SelectHTMLAttributes<HTMLSelectElement>) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1 block font-medium">
        {label}
      </label>
      <select
        id={id}
        aria-invalid={errors.length > 0 || undefined}
        aria-describedby={errors.length ? `${id}-errors` : hint ? `${id}-hint` : undefined}
        className={[
          "w-full rounded-input border bg-white px-3 py-2.5 outline-none focus:border-green2 focus:ring-3 focus:ring-green2/20",
          errors.length ? "border-red" : "border-field",
        ].join(" ")}
        {...select}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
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

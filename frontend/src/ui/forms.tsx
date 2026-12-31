import { useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";

type FieldProps = { label: string; hint?: ReactNode; error?: string | null; hideLabel?: boolean };

function Field({ label, hint, error, hideLabel, id, children }: FieldProps & { id: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className={hideLabel ? "sr-only" : "mb-1 block text-[0.9rem] font-medium"}>
        {label}
      </label>
      {children}
      {hint && !error && (
        <p id={`${id}-hint`} className="mt-1 text-[0.85rem] text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} role="alert" className="mt-1 text-[0.85rem] text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

const describe = (id: string, hint: ReactNode, error?: string | null) => ({
  id,
  "aria-invalid": error ? true : undefined,
  "aria-describedby": error ? `${id}-error` : hint ? `${id}-hint` : undefined,
});

export function Input({ label, hint, error, hideLabel, className = "", ...rest }: FieldProps & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <Field {...{ label, hint, error, hideLabel, id }}>
      <input {...rest} {...describe(id, hint, error)} className={`control ${className}`} />
    </Field>
  );
}

export function TextArea({ label, hint, error, hideLabel, className = "", ...rest }: FieldProps & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const id = useId();
  return (
    <Field {...{ label, hint, error, hideLabel, id }}>
      <textarea rows={3} {...rest} {...describe(id, hint, error)} className={`control ${className}`} />
    </Field>
  );
}

export type Option = { value: string; label: string; disabled?: boolean };

export function Select({
  label, hint, error, hideLabel, options, placeholder, className = "", ...rest
}: FieldProps & Omit<SelectHTMLAttributes<HTMLSelectElement>, "children"> & { options: Option[]; placeholder?: string }) {
  const id = useId();
  return (
    <Field {...{ label, hint, error, hideLabel, id }}>
      <select {...rest} {...describe(id, hint, error)} className={`control ${className}`}>
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value} disabled={option.disabled}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  );
}

export function Checkbox({ label, hint, ...rest }: { label: string; hint?: ReactNode } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div className="flex items-start gap-2.5">
      <input type="checkbox" {...rest} {...describe(id, hint)} className="mt-1 size-4 shrink-0 accent-brand" />
      <div>
        <label htmlFor={id}>{label}</label>
        {hint && (
          <p id={`${id}-hint`} className="text-[0.85rem] text-muted">
            {hint}
          </p>
        )}
      </div>
    </div>
  );
}

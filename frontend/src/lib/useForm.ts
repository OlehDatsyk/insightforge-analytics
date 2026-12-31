import { useState, type FormEvent } from "react";
import { ApiError, messageOf } from "~/api/client";

/** Sends a form once, and puts the server's message next to the field it is about. */
export function useSubmit(send: () => Promise<unknown>, fields: string[] = []) {
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{ message: string; field: string | null }>();
  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setFailure(undefined);
    try {
      await send();
    } catch (error) {
      const field = error instanceof ApiError ? error.field : null;
      setFailure({ message: messageOf(error), field: field && fields.includes(field) ? field : null });
    } finally {
      setBusy(false);
    }
  };
  return {
    busy,
    onSubmit,
    /** Message for one field. */
    errorOf: (field: string) => (failure?.field === field ? failure.message : null),
    /** Message that belongs to no field. */
    error: failure && !failure.field ? failure.message : null,
  };
}

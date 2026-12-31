import { CheckCircle2, OctagonAlert, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { messageOf } from "~/api/client";
import { Button, IconButton } from "./basics";

/** The browser's own dialog: it keeps the focus inside and closes with Escape. */
export function Dialog({ title, onClose, children, wide = false }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      className={`card m-auto max-h-[90dvh] w-[calc(100%-2rem)] overflow-auto p-0 ${wide ? "max-w-3xl" : "max-w-lg"}`}
    >
      <div className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-line bg-surface py-2.5 pr-2.5 pl-5">
        <h2 className="text-lg">{title}</h2>
        <IconButton label="Close" icon={X} onClick={onClose} />
      </div>
      <div className="p-5">{children}</div>
    </dialog>
  );
}

export function Confirm({ title, action, onConfirm, onClose, children }: { title: string; action: string; onConfirm: () => Promise<unknown>; onClose: () => void; children: ReactNode }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  return (
    <Dialog title={title} onClose={onClose}>
      <div className="space-y-4">
        <div>{children}</div>
        {error && <p role="alert" className="text-danger">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button
            look="danger"
            busy={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await onConfirm();
                onClose();
              } catch (problem) {
                setError(messageOf(problem));
                setBusy(false);
              }
            }}
          >
            {action}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

type Toast = { id: number; text: string; bad: boolean };
type Notify = { done: (text: string) => void; failed: (error: unknown) => void };
const ToastContext = createContext<Notify>({ done: () => {}, failed: () => {} });
export const useNotify = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);
  const remove = useCallback((id: number) => setToasts((all) => all.filter((t) => t.id !== id)), []);
  const notify = useMemo<Notify>(() => {
    const add = (text: string, bad: boolean) => {
      const id = next.current++;
      setToasts((all) => [...all.slice(-2), { id, text, bad }]);
      setTimeout(() => remove(id), bad ? 9000 : 4500);
    };
    return { done: (text) => add(text, false), failed: (error) => add(messageOf(error), true) };
  }, [remove]);
  return (
    <ToastContext value={notify}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-4 bottom-4 z-50 flex flex-col items-end gap-2">
        {toasts.map((toast) => (
          <div key={toast.id} className="pointer-events-auto flex max-w-md items-start gap-2.5 rounded-lg bg-ink py-2 pr-1.5 pl-3.5 text-white shadow-lg">
            {toast.bad ? <OctagonAlert size={18} className="mt-1 shrink-0 text-ember" aria-hidden /> : <CheckCircle2 size={18} className="mt-1 shrink-0" aria-hidden />}
            <p className="py-0.5">{toast.text}</p>
            <button type="button" aria-label="Dismiss" onClick={() => remove(toast.id)} className="grid size-7 shrink-0 place-items-center rounded-md hover:bg-white/15">
              <X size={15} aria-hidden />
            </button>
          </div>
        ))}
      </div>
    </ToastContext>
  );
}

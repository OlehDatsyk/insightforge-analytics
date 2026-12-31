import { AlertTriangle, CheckCircle2, Clock, Info, LoaderCircle, OctagonAlert, type LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Link, type LinkProps } from "react-router";
import { messageOf } from "~/api/client";

type Look = "primary" | "secondary" | "quiet" | "danger";
const LOOKS: Record<Look, string> = {
  primary: "bg-brand text-white hover:bg-brand-dark",
  secondary: "bg-surface text-ink border border-control hover:border-ink",
  quiet: "text-ink hover:bg-brand-soft",
  danger: "bg-danger text-white hover:brightness-90",
};
const button = (look: Look, small: boolean) =>
  `inline-flex items-center justify-center gap-2 rounded-lg font-medium whitespace-nowrap transition-colors disabled:opacity-55 ${LOOKS[look]} ${small ? "min-h-8 px-2.5 text-[0.87rem]" : "min-h-10 px-4"}`;

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { look?: Look; small?: boolean; busy?: boolean; icon?: LucideIcon };

export function Button({ look = "secondary", small = false, busy = false, icon: Icon, children, className = "", ...rest }: ButtonProps) {
  return (
    <button type="button" {...rest} disabled={rest.disabled || busy} className={`${button(look, small)} ${className}`}>
      {busy ? <LoaderCircle size={17} className="animate-spin" aria-hidden /> : Icon ? <Icon size={17} aria-hidden /> : null}
      {children}
    </button>
  );
}

export function LinkButton({ look = "secondary", small = false, icon: Icon, children, className = "", ...rest }: LinkProps & { look?: Look; small?: boolean; icon?: LucideIcon }) {
  return (
    <Link {...rest} className={`${button(look, small)} ${className}`}>
      {Icon && <Icon size={17} aria-hidden />}
      {children}
    </Link>
  );
}

/** A button with only an icon; the label is read by screen readers and shown as a tooltip. */
export function IconButton({ label, icon: Icon, className = "", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; icon: LucideIcon }) {
  return (
    <button
      type="button"
      {...rest}
      aria-label={label}
      title={label}
      className={`inline-grid size-9 shrink-0 place-items-center rounded-lg text-muted hover:bg-brand-soft hover:text-ink disabled:opacity-40 ${className}`}
    >
      <Icon size={18} aria-hidden />
    </button>
  );
}

const TONES = {
  neutral: "bg-canvas text-muted border-line",
  info: "bg-brand-soft text-brand-dark border-brand/20",
  good: "bg-good-soft text-good border-good/20",
  warn: "bg-warn-soft text-warn border-warn/20",
  bad: "bg-danger-soft text-danger border-danger/20",
};
export type Tone = keyof typeof TONES;

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[0.8rem] font-medium ${TONES[tone]}`}>{children}</span>;
}

const STATUS = {
  queued: { tone: "neutral", icon: Clock, text: "Waiting" },
  processing: { tone: "info", icon: LoaderCircle, text: "Processing" },
  ready: { tone: "good", icon: CheckCircle2, text: "Ready" },
  failed: { tone: "bad", icon: OctagonAlert, text: "Failed" },
} as const;

export function StatusBadge({ status }: { status: keyof typeof STATUS }) {
  const { tone, icon: Icon, text } = STATUS[status];
  return (
    <Badge tone={tone}>
      <Icon size={13} aria-hidden className={status === "processing" ? "animate-spin" : ""} />
      {text}
    </Badge>
  );
}

const NOTE_ICONS = { neutral: Info, info: Info, good: CheckCircle2, warn: AlertTriangle, bad: OctagonAlert };

export function Note({ tone = "info", children, action }: { tone?: Tone; children: ReactNode; action?: ReactNode }) {
  const Icon = NOTE_ICONS[tone];
  return (
    <div className={`flex items-start gap-2.5 rounded-lg border px-3 py-2.5 ${TONES[tone]}`} role={tone === "bad" ? "alert" : undefined}>
      <Icon size={18} aria-hidden className="mt-0.5 shrink-0" />
      <div className="min-w-0 grow">{children}</div>
      {action}
    </div>
  );
}

export function Loading({ text = "Loading…" }: { text?: string }) {
  return (
    <p role="status" className="flex items-center gap-2 py-8 text-muted">
      <LoaderCircle size={18} className="animate-spin" aria-hidden /> {text}
    </p>
  );
}

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <Note tone="bad" action={retry && <Button small onClick={retry}>Try again</Button>}>
      {messageOf(error)}
    </Note>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="card flex flex-col items-start gap-3 px-6 py-8">
      <h2 className="text-lg">{title}</h2>
      {children && <div className="max-w-prose text-muted">{children}</div>}
      {action && <div className="flex flex-wrap gap-2 pt-1">{action}</div>}
    </div>
  );
}

export function PageHeader({ title, badge, children, actions }: { title: string; badge?: ReactNode; children?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-2xl">{title}</h1>
          {badge}
        </div>
        {children && <div className="mt-1 max-w-[70ch] text-muted">{children}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

export function Section({ title, children, actions, id }: { title: string; children: ReactNode; actions?: ReactNode; id?: string }) {
  return (
    <section className="card p-4 sm:p-5" aria-label={title} id={id}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

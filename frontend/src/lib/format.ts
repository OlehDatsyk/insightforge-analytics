import type { Kind, Value } from "~/api/types";

const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const two = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const one = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const small = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 3 });
const short = new Intl.NumberFormat("en-US", { notation: "compact", maximumSignificantDigits: 3 });

/** The same rules as in the PDF (backend/app/reports/pdf.py), so that both show the same text. */
export function formatValue(value: Value | undefined, kind: Kind = "number"): string {
  if (value === null || value === undefined) return "–";
  if (typeof value !== "number") return String(value);
  if (kind === "percent") return `${one.format(value)}%`;
  if (Number.isInteger(value) && Math.abs(value) < 1e15) return whole.format(value);
  if (Math.abs(value) >= 1e15) return value.toExponential(2);
  if (Math.abs(value) < 0.01) return small.format(value);
  return two.format(value);
}

/** Labels of one axis. If it reaches 10,000, all of them are short: 6K, 12K, 18K. */
export function tickFormat(values: unknown[]): (value: number) => string {
  const long = values.some((value) => typeof value === "number" && Math.abs(value) >= 10_000);
  const plain = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 6 });
  return (value) => (long ? short : plain).format(value);
}

/** A cell of the uploaded data, without rounding. */
export function formatCell(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return new Intl.NumberFormat("en-US", { maximumFractionDigits: 15 }).format(value);
  return String(value);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${Math.round(bytes / 1024)} KB`;
  return `${one.format(bytes / 1024 ** 2)} MB`;
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function timeAgo(iso: string, now = Date.now()): string {
  const minutes = Math.round((now - new Date(iso).getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return hours === 1 ? "1 hour ago" : `${hours} hours ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return days === 1 ? "yesterday" : `${days} days ago`;
  return formatDate(iso);
}

export const plural = (count: number, word: string, many = `${word}s`) => `${whole.format(count)} ${count === 1 ? word : many}`;

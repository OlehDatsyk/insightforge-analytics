import { ChevronLeft, ChevronRight } from "lucide-react";
import { formatValue } from "~/lib/format";
import { IconButton } from "./basics";

export function Pager({ page, size, total, onChange }: { page: number; size: number; total: number; onChange: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (total <= size && page === 1) return null;
  const number = (value: number) => formatValue(value, "integer");
  return (
    <nav aria-label="Pages" className="numbers mt-3 flex items-center justify-between gap-3 text-[0.9rem] text-muted">
      <span>
        {number(Math.min(total, (page - 1) * size + 1))}–{number(Math.min(total, page * size))} of {number(total)}
      </span>
      <span className="flex items-center gap-1">
        <IconButton label="Previous page" icon={ChevronLeft} disabled={page <= 1} onClick={() => onChange(page - 1)} />
        Page {number(page)} of {number(pages)}
        <IconButton label="Next page" icon={ChevronRight} disabled={page >= pages} onClick={() => onChange(page + 1)} />
      </span>
    </nav>
  );
}

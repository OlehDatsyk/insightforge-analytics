import type { Row, TableColumn } from "~/api/types";
import { formatValue } from "~/lib/format";

/** A table of calculated values. Wide tables scroll inside their own area. */
export function DataTable({ columns, rows, caption, maxHeight = "28rem" }: { columns: TableColumn[]; rows: Row[]; caption: string; maxHeight?: string }) {
  return (
    <div className="overflow-auto rounded-lg border border-line" style={{ maxHeight }} tabIndex={0} role="region" aria-label={caption}>
      <table className="numbers w-full text-[0.9rem]">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 bg-canvas">
          <tr>
            {columns.map((column) => (
              <th key={column.key} scope="col" className={`border-b border-line px-3 py-2 font-medium text-muted ${column.kind === "text" ? "text-left" : "text-right"}`}>
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} className="border-b border-line last:border-0">
              {columns.map((column) => (
                <td key={column.key} className={`px-3 py-1.5 ${column.kind === "text" ? "text-left" : "text-right whitespace-nowrap"}`}>
                  {formatValue(row[column.key], column.kind)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

import { ChartColumn, Download, Table2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { ChartData } from "~/api/types";
import { IconButton } from "~/ui/basics";
import { DataTable } from "~/ui/DataTable";
import { ChartView } from "./ChartView";
import { asTable } from "./theme";

/** A chart with its notes, a table with the same values, and an export. */
export function ChartPanel({
  data, name, height = 320, stale = false, onExport, actions, showNotes = true, switchable = true,
}: { data: ChartData; name: string; height?: number | "fill"; stale?: boolean; onExport?: () => void; actions?: ReactNode; showNotes?: boolean; switchable?: boolean }) {
  const [asRows, setAsRows] = useState(false);
  const canSwitch = switchable && data.type !== "table" && data.type !== "kpi" && data.rows.length > 0;
  const table = asRows && canSwitch ? asTable(data) : null;
  const fill = height === "fill";
  return (
    <div className={fill ? "flex h-full min-h-0 flex-col" : ""}>
      {(canSwitch || onExport || actions) && (
        <div className={`mb-1 flex shrink-0 justify-end gap-0.5 ${fill ? "-mt-9" : ""}`}>
          {canSwitch && (
            <IconButton label={asRows ? "Show as chart" : "Show as table"} icon={asRows ? ChartColumn : Table2} aria-pressed={asRows} onClick={() => setAsRows(!asRows)} />
          )}
          {onExport && <IconButton label="Download the values as CSV" icon={Download} onClick={onExport} />}
          {actions}
        </div>
      )}
      <div className={`transition-opacity ${stale ? "opacity-50" : ""} ${fill ? "min-h-0 grow" : ""}`} style={fill || data.type === "kpi" ? undefined : { height }}>
        {table ? <DataTable {...table} caption={name} maxHeight="100%" /> : <ChartView data={data} name={name} />}
      </div>
      {showNotes && !!data.notes?.length && <p className="mt-2 shrink-0 text-[0.85rem] text-muted">{data.notes.join(" ")}</p>}
    </div>
  );
}

import type { ChartData, Row } from "~/api/types";

/** Checked for colour blindness and contrast. The order is fixed; the PDF uses the same (backend/app/reports/pdf.py). */
export const COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"] as const;
export const color = (index: number) => COLORS[index % COLORS.length] as string;
export const INK = "#191919";
export const MUTED = "#666666";
export const GRID = "#e7e7e7";
export const AXIS = "#c2c2c2";
export const CRITICAL = "#dc3c3d";

/** Categories are drawn as horizontal bars, because their names need room. */
export const isHorizontal = (data: ChartData) => data.type === "bar" && data.x?.kind === "category";

/** The range of a forecast as one value per row, as the area chart needs it. */
export function withBand(rows: Row[]): Row[] {
  return rows.map((row) => ({ ...row, band: typeof row.low === "number" && typeof row.high === "number" ? [row.low, row.high] : null }) as unknown as Row);
}

/** The plotted values as a table, for everybody who cannot or does not want to read the chart. */
export function asTable(data: ChartData) {
  if (data.columns?.length) return { columns: data.columns, rows: data.rows };
  const label = { key: "label", label: data.x?.label ?? "", kind: "text" as const };
  if (data.type === "scatter") {
    const names = new Map(data.series.map((s) => [s.key, s.label]));
    const columns = [
      { key: "x", label: data.x?.label ?? "x", kind: "number" as const },
      { key: "y", label: data.value_label ?? "y", kind: "number" as const },
      ...(data.series.length > 1 ? [{ key: "group", label: "Group", kind: "text" as const }] : []),
    ];
    return { columns, rows: data.rows.map((row) => ({ ...row, group: names.get(String(row.series)) ?? "" })) };
  }
  const extra =
    data.type === "pie"
      ? [{ key: "share", label: "Share", kind: "percent" as const }]
      : data.type === "forecast"
        ? [
            { key: "low", label: "Low", kind: "number" as const },
            { key: "high", label: "High", kind: "number" as const },
          ]
        : [];
  return { columns: [label, ...data.series, ...extra], rows: data.rows };
}

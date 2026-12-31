import { ArrowDownRight, ArrowRight, ArrowUpRight } from "lucide-react";
import {
  Area, Bar, CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart, ReferenceDot, ReferenceLine, ResponsiveContainer, Scatter,
  ScatterChart, Tooltip, XAxis, YAxis,
} from "recharts";
import type { ChartData, Kpi, Row } from "~/api/types";
import { formatValue, tickFormat } from "~/lib/format";
import { DataTable } from "~/ui/DataTable";
import { AXIS, color, CRITICAL, GRID, INK, isHorizontal, MUTED, withBand } from "./theme";

const TICK = { fill: MUTED, fontSize: 12 };
const shorten = (text: string, length: number) => (text.length > length ? `${text.slice(0, length - 1)}…` : text);

type Entry = { name: string; value: string; color: string };

function Tip({ title, entries }: { title: string; entries: Entry[] }) {
  return (
    <div className="numbers max-w-72 rounded-lg border border-line bg-surface px-3 py-2 text-[0.85rem] shadow-lg">
      {title && <p className="mb-1 font-medium">{title}</p>}
      {entries.map((entry) => (
        <p key={entry.name} className="flex items-center gap-2">
          <span className="size-2.5 shrink-0 rounded-[3px]" style={{ background: entry.color }} />
          <span className="text-muted">{entry.name}</span>
          <span className="ml-auto pl-3 font-medium">{entry.value}</span>
        </p>
      ))}
    </div>
  );
}

function RowTip({ active, payload, data }: { active?: boolean; payload?: readonly { payload?: Row }[]; data: ChartData }) {
  const row = payload?.[0]?.payload;
  if (!active || !row) return null;
  const entries = data.series
    .map((s, index) => ({ name: s.label, value: row[s.key], kind: s.kind, color: color(index) }))
    .filter((entry) => entry.value !== undefined && entry.value !== null)
    .map((entry) => ({ ...entry, value: formatValue(entry.value, entry.kind) }));
  if (typeof row.share === "number") entries.push({ name: "Share", value: formatValue(row.share, "percent"), kind: "percent", color: "transparent" });
  if (typeof row.low === "number")
    entries.push({ name: data.band_label ?? "Range", value: `${formatValue(row.low)} – ${formatValue(row.high)}`, kind: "number", color: `${color(1)}55` });
  return <Tip title={String(row.label ?? "")} entries={entries} />;
}

export function Legend({ data }: { data: ChartData }) {
  if (data.series.length < 2 || data.type === "pie" || data.type === "table") return null;
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[0.85rem]" aria-label="Legend">
      {data.series.map((series, index) => (
        <li key={series.key} className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-[3px]" style={{ background: color(index) }} aria-hidden />
          {series.label}
        </li>
      ))}
    </ul>
  );
}

function KpiView({ kpi }: { kpi: Kpi }) {
  const change = kpi.change_percent ?? null;
  const difference = kpi.change ?? null;
  const Arrow = !difference ? ArrowRight : difference > 0 ? ArrowUpRight : ArrowDownRight;
  const points = (kpi.trend ?? []).filter((value): value is number => value !== null);
  return (
    <div className="flex h-full flex-col gap-1 overflow-hidden py-1">
      <p className="text-[0.9rem] text-muted">
        {kpi.label}
        {kpi.period && `, ${kpi.period}`}
      </p>
      <p className="numbers text-3xl leading-tight font-semibold">{formatValue(kpi.value, kpi.kind)}</p>
      {kpi.previous_period && (
        <p className="numbers flex flex-wrap items-center gap-1 text-[0.9rem]">
          <Arrow size={16} aria-hidden />
          <span className="font-medium">{change !== null ? `${change > 0 ? "+" : ""}${formatValue(change, "percent")}` : difference !== null ? `${difference > 0 ? "+" : ""}${formatValue(difference)}` : "No comparison"}</span>
          <span className="text-muted">
            from {formatValue(kpi.previous, kpi.kind)} in {kpi.previous_period}
          </span>
        </p>
      )}
      {points.length > 2 && <Sparkline values={points} />}
    </div>
  );
}

function Sparkline({ values }: { values: number[] }) {
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const at = (value: number, index: number) => `${(index / (values.length - 1)) * 116 + 2},${26 - ((value - low) / span) * 22}`;
  const [x, y] = at(values.at(-1) ?? 0, values.length - 1).split(",");
  return (
    <svg viewBox="0 0 122 30" className="mt-1 h-8 w-32 shrink-0" aria-hidden>
      <polyline points={values.map(at).join(" ")} fill="none" stroke={color(0)} strokeWidth="2" strokeLinejoin="round" />
      <circle cx={x} cy={y} r="3" fill={color(0)} />
    </svg>
  );
}

function PieView({ data }: { data: ChartData }) {
  const kind = data.series[0]?.kind;
  return (
    <div className="@container h-full">
    <div className="flex h-full min-h-40 flex-wrap items-center gap-4">
      <div className="h-full max-h-64 min-h-36 min-w-36 flex-1">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie data={data.rows} dataKey="s0" nameKey="label" innerRadius="58%" outerRadius="96%" stroke="#fff" strokeWidth={2} startAngle={90} endAngle={-270} isAnimationActive={false}>
              {data.rows.map((row, index) => (
                <Cell key={String(row.label)} fill={color(index)} />
              ))}
            </Pie>
            <Tooltip isAnimationActive={false} content={(props) => <RowTip {...(props as object)} data={data} />} />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="numbers min-w-44 flex-1 space-y-1 text-[0.88rem]" aria-label="Legend with values">
        {data.rows.map((row, index) => (
          <li key={String(row.label)} className="flex items-baseline gap-2">
            <span className="size-2.5 shrink-0 rounded-[3px]" style={{ background: color(index) }} aria-hidden />
            <span className="min-w-10 truncate" title={String(row.label)}>{String(row.label)}</span>
            <span className="ml-auto hidden whitespace-nowrap text-muted @md:inline">{formatValue(row.s0, kind)}</span>
            <span className="ml-auto w-13 shrink-0 @md:ml-0 text-right font-medium whitespace-nowrap">{formatValue(row.share, "percent")}</span>
          </li>
        ))}
      </ul>
    </div>
    </div>
  );
}

function ScatterView({ data }: { data: ChartData }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <ScatterChart margin={{ top: 8, right: 12, bottom: 18, left: 4 }}>
        <CartesianGrid stroke={GRID} />
        <XAxis type="number" dataKey="x" name={data.x?.label} tick={TICK} stroke={AXIS} tickFormatter={tickFormat(data.rows.map((row) => row.x))} domain={["auto", "auto"]} label={{ value: data.x?.label, position: "insideBottom", offset: -12, fill: MUTED, fontSize: 12 }} />
        <YAxis type="number" dataKey="y" name={data.value_label} tick={TICK} stroke={AXIS} tickFormatter={tickFormat(data.rows.map((row) => row.y))} width={56} domain={["auto", "auto"]} />
        <Tooltip
          isAnimationActive={false}
          cursor={{ stroke: AXIS }}
          content={({ active, payload }) => {
            const row = payload?.[0]?.payload as Row | undefined;
            if (!active || !row) return null;
            const index = data.series.findIndex((s) => s.key === row.series);
            const entries = [
              { name: data.x?.label ?? "x", value: formatValue(row.x), color: "transparent" },
              { name: data.value_label ?? "y", value: formatValue(row.y), color: color(index) },
            ];
            return <Tip title={data.series.length > 1 ? (data.series[index]?.label ?? "") : ""} entries={entries} />;
          }}
        />
        {data.series.map((series, index) => (
          <Scatter key={series.key} name={series.label} data={data.rows.filter((row) => row.series === series.key)} fill={color(index)} fillOpacity={0.5} isAnimationActive={false} />
        ))}
      </ScatterChart>
    </ResponsiveContainer>
  );
}

/** Bars, lines, areas, histograms and forecasts share one drawing. */
function CartesianView({ data }: { data: ChartData }) {
  const horizontal = isHorizontal(data);
  const { series, stacked } = data;
  const rows = data.type === "forecast" ? withBand(data.rows) : data.rows;
  const longest = Math.max(0, ...rows.map((row) => String(row.label).length));
  const ticks = tickFormat(rows.map((row) => (stacked ? series.reduce((sum, s) => sum + Number(row[s.key] ?? 0), 0) : Math.max(...series.map((s) => Math.abs(Number(row[s.key] ?? 0))), Number(row.high ?? 0)))));
  const tooltip = (
    <Tooltip isAnimationActive={false} cursor={{ fill: "#14202b0a", stroke: AXIS }} content={(props) => <RowTip {...(props as object)} data={data} />} />
  );
  const shape = (index: number) => {
    const item = series[index]!;
    const paint = color(index);
    const common = { dataKey: item.key, name: item.label, isAnimationActive: false };
    if (data.type === "bar" || data.type === "histogram") {
      const last = !stacked || index === series.length - 1;
      return (
        <Bar
          key={item.key}
          {...common}
          fill={paint}
          stackId={stacked ? "all" : undefined}
          maxBarSize={data.type === "histogram" ? undefined : 24}
          stroke={stacked ? "#fff" : undefined}
          radius={last ? (horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]) : 0}
        />
      );
    }
    const dot = rows.length <= 2 ? { r: 4, fill: paint, strokeWidth: 0 } : false;
    const line = { ...common, stroke: paint, strokeWidth: 2, dot, activeDot: { r: 5, stroke: "#fff", strokeWidth: 2 }, type: "linear" as const };
    if (data.type === "area") return <Area key={item.key} {...line} fill={paint} fillOpacity={stacked ? 0.75 : 0.12} stackId={stacked ? "all" : undefined} />;
    return <Line key={item.key} {...line} strokeDasharray={item.key === "forecast" ? "6 4" : undefined} />;
  };
  return (
    <ResponsiveContainer width="100%" height="100%">
      <ComposedChart data={rows} layout={horizontal ? "vertical" : "horizontal"} margin={{ top: 8, right: 16, bottom: 0, left: 0 }} barCategoryGap={data.type === "histogram" ? 1 : "20%"} barGap={2}>
        <CartesianGrid stroke={GRID} horizontal={!horizontal} vertical={horizontal} />
        {horizontal ? (
          <>
            <XAxis type="number" tick={TICK} stroke={AXIS} tickFormatter={ticks} />
            <YAxis type="category" dataKey="label" tick={{ ...TICK, fill: INK }} stroke={AXIS} tickLine={false} width={Math.min(170, 24 + longest * 6.6)} tickFormatter={(text: string) => shorten(text, 22)} interval={0} />
            <ReferenceLine x={0} stroke={AXIS} />
          </>
        ) : (
          <>
            <XAxis dataKey="label" tick={TICK} stroke={AXIS} tickLine={false} minTickGap={18} tickFormatter={(text: string) => shorten(text, 20)} />
            <YAxis tick={TICK} stroke="transparent" tickFormatter={ticks} width={56} domain={data.type === "line" || data.type === "forecast" ? ["auto", "auto"] : undefined} />
            <ReferenceLine y={0} stroke={AXIS} />
          </>
        )}
        {tooltip}
        {data.type === "forecast" && <Area dataKey="band" stroke="none" fill={color(1)} fillOpacity={0.18} isAnimationActive={false} activeDot={false} />}
        {series.map((_, index) => shape(index))}
        {data.marks?.map((mark) => {
          const row = rows.find((candidate) => candidate.x === mark);
          return row && typeof row.s0 === "number" ? <ReferenceDot key={mark} x={String(row.label)} y={row.s0} r={6} fill={CRITICAL} stroke="#fff" strokeWidth={2} /> : null;
        })}
      </ComposedChart>
    </ResponsiveContainer>
  );
}

const WORDS: Partial<Record<ChartData["type"], string>> = {
  bar: "Bar chart", line: "Line chart", area: "Area chart", pie: "Ring chart", scatter: "Scatter chart", histogram: "Histogram", forecast: "Forecast chart",
};

/** Draws any calculated chart. The parent decides about the height. */
export function ChartView({ data, name }: { data: ChartData; name: string }) {
  if (data.type === "kpi") return data.kpi ? <KpiView kpi={data.kpi} /> : <NoData data={data} />;
  if (!data.rows.length) return <NoData data={data} />;
  if (data.type === "table") return <DataTable columns={data.columns ?? []} rows={data.rows} caption={name} maxHeight="100%" />;
  const label = `${WORDS[data.type]}: ${name}. ${data.rows.length} values. The same values are available as a table.`;
  const perRow = 14 + (data.stacked ? 14 : data.series.length * 14);
  return (
    <figure aria-label={label} className="flex h-full flex-col gap-2">
      <Legend data={data} />
      <div className="min-h-0 grow overflow-y-auto">
        <div className="h-full" style={isHorizontal(data) ? { minHeight: data.rows.length * perRow + 34 } : { minHeight: 120 }}>
          {data.type === "pie" ? <PieView data={data} /> : data.type === "scatter" ? <ScatterView data={data} /> : <CartesianView data={data} />}
        </div>
      </div>
    </figure>
  );
}

function NoData({ data }: { data: ChartData }) {
  return <p className="grid h-full place-items-center p-4 text-center text-muted">{data.notes?.[0] ?? "There are no values to show."}</p>;
}


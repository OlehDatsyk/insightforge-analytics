import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChartColumn, Download, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api, download } from "~/api/client";
import type { Analysis, DatasetDetail, Grain, Metric, Op, Step, StepResult } from "~/api/types";
import { timeAgo } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { defaults, GRAINS, isDate, isNumber, names, OPERATIONS, options } from "~/spec/labels";
import { DatasetSelect, FilterEditor, MetricPicker, usable, useDataset, useReadyDatasets } from "~/spec/pickers";
import { Button, Empty, Failure, LinkButton, Loading, PageHeader, Section } from "~/ui/basics";
import { Checkbox, Input, Select } from "~/ui/forms";
import { useNotify } from "~/ui/overlays";
import { ResultView } from "~/ui/ResultView";

/** All fields of all operations; only those of the chosen operation are sent. */
type Fields = {
  op: Op;
  metric: Metric;
  group: string;
  date: string;
  grain: Grain;
  column: string;
  columns: string[];
  horizon: number;
  confidence: 80 | 90 | 95;
  bins: number;
  method: "iqr" | "mad";
  filters: DatasetFilters;
};
type DatasetFilters = NonNullable<Extract<Step, { op: "trend" }>["filters"]>;

const NEEDS_DATE: Op[] = ["trend", "anomalies", "forecast", "compare_periods"];
/** The saved chart shows exactly what the title says; the others also mark or add something. */
const PLAIN: Op[] = ["aggregate", "compare_groups", "distribution"];
const TIMED: Op[] = [...NEEDS_DATE, "aggregate"];

export function Explore() {
  const ws = useWorkspace();
  useTitle("Explore");
  const [params, setParams] = useSearchParams();
  const datasets = useReadyDatasets();
  const analysisId = params.get("analysis");
  const analysis = useQuery({
    queryKey: [ws.id, "analysis", analysisId],
    enabled: !!analysisId,
    queryFn: ({ signal }) => api.get<Analysis>(ws.api(`/analyses/${analysisId}`), signal),
  });
  const datasetId = analysis.data?.dataset_id ?? params.get("dataset") ?? datasets.data?.[0]?.id;
  const dataset = useDataset(analysisId && !analysis.data ? undefined : datasetId);

  if (datasets.isPending || (analysisId && analysis.isPending)) return <Loading />;
  if (datasets.isError) return <Failure error={datasets.error} retry={() => void datasets.refetch()} />;
  if (!datasets.data.length)
    return (
      <>
        <PageHeader title="Explore" />
        <Empty title="There is no dataset to explore yet" action={<LinkButton look="primary" to={ws.to("/datasets")}>Go to datasets</LinkButton>}>
          Add a file first. Every number is calculated on the server from the rows of your file.
        </Empty>
      </>
    );
  return (
    <>
      <PageHeader title="Explore">Every number here is calculated from the rows of your file, not by a language model.</PageHeader>
      {analysis.isError && <div className="mb-4"><Failure error={analysis.error} /></div>}
      {dataset.isError ? (
        <Failure error={dataset.error} retry={() => void dataset.refetch()} />
      ) : dataset.data ? (
        <Workbench key={`${dataset.data.id}-${analysisId}`} dataset={dataset.data} saved={analysis.data} onDataset={(id) => setParams(id ? { dataset: id } : {})} />
      ) : (
        <Loading />
      )}
    </>
  );
}

function start(dataset: DatasetDetail, saved?: Analysis): Fields {
  const first = defaults(dataset.columns);
  const request = (saved?.request ?? {}) as Partial<Record<string, unknown>>;
  const metrics = request.metrics as Metric[] | undefined;
  const groups = request.group_by as string | string[] | undefined;
  return {
    op: (saved?.kind as Op | undefined) ?? "summary",
    metric: (request.metric as Metric | undefined) ?? metrics?.[0] ?? first.metric,
    group: (Array.isArray(groups) ? groups[0] : groups) ?? (saved ? "" : (first.category?.name ?? "")),
    date: (request.date_column as string | undefined) ?? (saved?.kind === "aggregate" ? "" : (first.date?.name ?? "")),
    grain: (request.grain as Grain | undefined) ?? first.grain,
    column: (request.column as string | undefined) ?? first.measure?.name ?? "",
    columns: (request.columns as string[] | undefined) ?? [],
    horizon: (request.horizon as number | undefined) ?? 6,
    confidence: (request.confidence as Fields["confidence"] | undefined) ?? 95,
    bins: (request.bins as number | undefined) ?? 20,
    method: (request.method as Fields["method"] | undefined) ?? "iqr",
    filters: (request.filters as DatasetFilters | undefined) ?? [],
  };
}

function toStep(f: Fields): Step {
  const filters = usable(f.filters);
  const series = { date_column: f.date, metric: f.metric, grain: f.grain, filters };
  switch (f.op) {
    case "quality":
      return { op: "quality" };
    case "summary":
      return { op: "summary", filters };
    case "aggregate":
      return { op: "aggregate", metrics: [f.metric], group_by: f.group ? [f.group] : [], date_column: f.date || null, grain: f.date ? f.grain : null, filters, descending: true, limit: 500 };
    case "compare_groups":
      return { op: "compare_groups", group_by: f.group, metric: f.metric, filters };
    case "compare_periods":
      return { op: "compare_periods", ...series, group_by: f.group || null };
    case "trend":
      return { op: "trend", ...series };
    case "anomalies":
      return { op: "anomalies", ...series };
    case "forecast":
      return { op: "forecast", ...series, horizon: f.horizon, confidence: f.confidence };
    case "outliers":
      return { op: "outliers", column: f.column, method: f.method, filters };
    case "distribution":
      return { op: "distribution", column: f.column, bins: f.bins, filters };
    case "correlation":
      return { op: "correlation", columns: f.columns, filters };
  }
}

/** Why the analysis cannot start yet, or nothing. */
function missing(f: Fields, dataset: DatasetDetail): string | null {
  if (NEEDS_DATE.includes(f.op) && !dataset.columns.some(isDate)) return "This analysis needs a date column, and this dataset has none.";
  if (["outliers", "distribution"].includes(f.op) && !f.column) return "This analysis needs a number column, and this dataset has none.";
  if (f.op === "correlation" && dataset.columns.filter(isNumber).length < 2) return "This analysis needs at least two number columns.";
  if (f.op === "compare_groups" && !f.group) return "Choose what to compare.";
  if (NEEDS_DATE.includes(f.op) && !f.date) return "Choose a date column.";
  return null;
}

function Workbench({ dataset, saved, onDataset }: { dataset: DatasetDetail; saved?: Analysis; onDataset: (id: string) => void }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const notify = useNotify();
  const navigate = useNavigate();
  const [fields, setFields] = useState(() => start(dataset, saved));
  const set = (change: Partial<Fields>) => setFields((old) => ({ ...old, ...change }));
  const run = useMutation({
    mutationFn: ({ step, save }: { step: Step; save: boolean }) => api.post<StepResult>(ws.api(`/datasets/${dataset.id}/analyze`), { step, save }),
    onSuccess: (_, { save }) => save && void client.invalidateQueries({ queryKey: [ws.id, "analyses"] }),
  });
  const problem = missing(fields, dataset);
  const go = (save: boolean) => run.mutate({ step: toStep(fields), save });

  // The page opens with a result instead of an empty area.
  const { mutate } = run;
  useEffect(() => {
    mutate({ step: toStep(start(dataset, saved)), save: false });
  }, [dataset, saved, mutate]);

  const numbers = dataset.columns.filter(isNumber);
  const dates = dataset.columns.filter(isDate);
  const op = fields.op;
  const result = run.data;
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[20rem_minmax(0,1fr)]">
      <form
        className="card space-y-4 p-4 lg:sticky lg:top-5 lg:max-h-[calc(100dvh-2.5rem)] lg:overflow-y-auto"
        aria-label="Analysis settings"
        onSubmit={(event) => {
          event.preventDefault();
          if (!problem) go(true);
        }}
      >
        <DatasetSelect value={dataset.id} onChange={onDataset} />
        <Select label="Analysis" value={op} hint={OPERATIONS[op].about} options={(Object.keys(OPERATIONS) as Op[]).map((id) => ({ value: id, label: OPERATIONS[id].name }))} onChange={(e) => set({ op: e.target.value as Op })} />
        {["aggregate", "compare_groups", ...NEEDS_DATE].includes(op) && (
          <MetricPicker columns={dataset.columns} value={fields.metric} onChange={(metric) => set({ metric })} only={op === "forecast" ? ["sum", "mean", "median", "min", "max", "count"] : undefined} />
        )}
        {["aggregate", "compare_groups", "compare_periods"].includes(op) && (
          <Select
            label={op === "compare_groups" ? "Groups to compare" : "Group by"}
            value={fields.group}
            placeholder={op === "compare_groups" ? "Choose a column…" : "No groups"}
            options={names(dataset.columns.filter((c) => !isDate(c)))}
            onChange={(e) => set({ group: e.target.value })}
          />
        )}
        {TIMED.includes(op) && !!dates.length && (
          <div className="grid grid-cols-2 gap-2">
            <Select label="Date" value={fields.date} placeholder={op === "aggregate" ? "Not over time" : undefined} options={names(dates)} onChange={(e) => set({ date: e.target.value })} />
            <Select label="Period" value={fields.grain} disabled={!fields.date} options={options(GRAINS)} onChange={(e) => set({ grain: e.target.value as Grain })} />
          </div>
        )}
        {op === "forecast" && (
          <div className="grid grid-cols-2 gap-2">
            <Input label="Periods ahead" type="number" min={1} max={60} required value={fields.horizon} onChange={(e) => set({ horizon: Number(e.target.value) })} />
            <Select
              label="Range"
              value={String(fields.confidence)}
              options={["80", "90", "95"].map((v) => ({ value: v, label: `${v}%` }))}
              onChange={(e) => set({ confidence: Number(e.target.value) as Fields["confidence"] })}
            />
          </div>
        )}
        {(op === "outliers" || op === "distribution") && <Select label="Number column" value={fields.column} options={names(numbers)} onChange={(e) => set({ column: e.target.value })} />}
        {op === "outliers" && (
          <Select
            label="Method"
            value={fields.method}
            options={[
              { value: "iqr", label: "Quartiles (usual box plot rule)" },
              { value: "mad", label: "Distance from the median" },
            ]}
            onChange={(e) => set({ method: e.target.value as Fields["method"] })}
          />
        )}
        {op === "distribution" && <Input label="Number of bars" type="number" min={2} max={100} required value={fields.bins} onChange={(e) => set({ bins: Number(e.target.value) })} />}
        {op === "correlation" && numbers.length > 2 && (
          <fieldset>
            <legend className="mb-1 text-[0.9rem] font-medium">Columns (none means all)</legend>
            <div className="max-h-44 space-y-1 overflow-auto">
              {numbers.map((c) => (
                <Checkbox key={c.name} label={c.name} checked={fields.columns.includes(c.name)} onChange={(e) => set({ columns: e.target.checked ? [...fields.columns, c.name] : fields.columns.filter((n) => n !== c.name) })} />
              ))}
            </div>
          </fieldset>
        )}
        {op !== "quality" && <FilterEditor dataset={dataset} value={fields.filters} onChange={(filters) => set({ filters })} />}
        {problem && <p className="text-[0.9rem] text-warn">{problem}</p>}
        <Button type="submit" look="primary" icon={Play} busy={run.isPending} disabled={!!problem} className="w-full">
          Run analysis
        </Button>
      </form>

      <div className="min-w-0 space-y-5">
        <div className="card p-4 sm:p-5" aria-live="polite" aria-busy={run.isPending}>
          {run.isError ? (
            <Failure error={run.error} />
          ) : result ? (
            <div className={run.isPending ? "opacity-50" : ""}>
              <ResultView result={result} />
              <div className="mt-4 flex flex-wrap gap-2">
                {result.chart && ws.can("analyst") && (
                  <Button small icon={ChartColumn} onClick={() => navigate(ws.to(`/charts/new?dataset=${dataset.id}`), { state: { spec: result.chart, name: PLAIN.includes(result.op) ? result.title : "" } })}>
                    Save as chart
                  </Button>
                )}
                {run.variables && (
                  <Button small icon={Download} onClick={() => void download(ws.api(`/datasets/${dataset.id}/analyze.csv`), { step: run.variables.step, save: false }).catch(notify.failed)}>
                    Values as CSV
                  </Button>
                )}
              </div>
            </div>
          ) : (
            <Loading text="Calculating…" />
          )}
        </div>
        <RecentAnalyses />
      </div>
    </div>
  );
}

function RecentAnalyses() {
  const ws = useWorkspace();
  const list = useQuery({ queryKey: [ws.id, "analyses"], queryFn: ({ signal }) => api.get<Analysis[]>(ws.api("/analyses"), signal) });
  if (!list.data?.length) return null;
  return (
    <Section title="Recent analyses">
      <ul className="-mx-2 divide-y divide-line">
        {list.data.slice(0, 10).map((item) => (
          <li key={item.id} className="flex items-center gap-3 px-2 py-1.5">
            <LinkButton look="quiet" small to={ws.to(`/explore?analysis=${item.id}`)} className="min-w-0 grow !justify-start">
              <span className="truncate">{item.title}</span>
            </LinkButton>
            <span className="shrink-0 text-[0.88rem] text-muted">{timeAgo(item.created_at)}</span>
          </li>
        ))}
      </ul>
    </Section>
  );
}

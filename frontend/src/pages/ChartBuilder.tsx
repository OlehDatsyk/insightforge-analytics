import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, X } from "lucide-react";
import { useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { api, download } from "~/api/client";
import type { Chart, ChartData, ChartSpec, Dashboard, DashboardRef, DatasetDetail, Grain, Metric } from "~/api/types";
import { ChartPanel } from "~/charts/ChartPanel";
import { addChart } from "~/lib/dashboards";
import { useSettled, useTitle, useUnsavedWarning } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { useSubmit } from "~/lib/useForm";
import { CHARTS, defaults, GRAINS, isDate, isNumber, metricLabel, names, options } from "~/spec/labels";
import { DatasetSelect, FilterEditor, MetricPicker, usable, useDataset, useReadyDatasets } from "~/spec/pickers";
import { Button, Empty, Failure, IconButton, LinkButton, Loading, Note, PageHeader } from "~/ui/basics";
import { Checkbox, Input, Select } from "~/ui/forms";
import { Confirm, Dialog, useNotify } from "~/ui/overlays";

export type Draft = Partial<ChartSpec> & Pick<ChartSpec, "type">;

export function ChartBuilder() {
  const ws = useWorkspace();
  const { chartId } = useParams();
  const [params, setParams] = useSearchParams();
  const datasets = useReadyDatasets();
  const chart = useQuery({
    queryKey: [ws.id, "chart", chartId],
    enabled: !!chartId,
    queryFn: ({ signal }) => api.get<Chart>(ws.api(`/charts/${chartId}`), signal),
  });
  const datasetId = chart.data?.dataset_id ?? (chartId ? undefined : (params.get("dataset") ?? datasets.data?.[0]?.id));
  const dataset = useDataset(datasetId);
  useTitle(chart.data?.name ?? (chartId ? undefined : "New chart"));

  const failed = chart.error ?? datasets.error ?? dataset.error;
  if (failed) return <Failure error={failed} />;
  if (!chartId && datasets.data && !datasets.data.length)
    return (
      <>
        <PageHeader title="New chart" />
        <Empty title="There is no dataset to draw yet" action={<LinkButton look="primary" to={ws.to("/datasets")}>Go to datasets</LinkButton>}>
          Add a file first.
        </Empty>
      </>
    );
  if (!dataset.data || (chartId && !chart.data)) return <Loading />;
  return <Builder key={`${dataset.data.id}-${chartId}`} dataset={dataset.data} chart={chart.data} onDataset={(id) => setParams(id ? { dataset: id } : {})} />;
}

export function firstDraft(dataset: Pick<DatasetDetail, "columns">): Draft {
  const { metric, date, category, grain, measure } = defaults(dataset.columns);
  if (date) return { type: "line", x: date.name, grain, metrics: [metric] };
  if (category) return { type: "bar", x: category.name, metrics: [metric] };
  return measure ? { type: "histogram", x: measure.name } : { type: "table", columns: dataset.columns.slice(0, 6).map((c) => c.name) };
}

/** Keeps the choices that still make sense when the kind of chart changes. */
export function changeType(draft: Draft, type: ChartSpec["type"], dataset: Pick<DatasetDetail, "columns">): Draft {
  const first = defaults(dataset.columns);
  const x = dataset.columns.find((c) => c.name === draft.x);
  const metrics = draft.metrics?.length ? draft.metrics : [first.metric];
  const filters = draft.filters ?? [];
  if (type === "scatter") {
    const [a, b] = first.measures;
    return { type, filters, x: x && isNumber(x) ? x.name : (a?.name ?? null), y: draft.y ?? b?.name ?? a?.name ?? null };
  }
  if (type === "histogram") return { type, filters, bins: draft.bins ?? 20, x: x && isNumber(x) ? x.name : (first.measure?.name ?? null) };
  if (type === "kpi") return { type, filters, metrics: metrics.slice(0, 1), compare: draft.compare ?? (first.date ? { date_column: first.date.name, grain: first.grain } : null) };
  if (type === "table") return { type, filters, ...(draft.x && draft.metrics?.length ? { x: draft.x, grain: draft.grain, metrics } : { columns: draft.columns?.length ? draft.columns : dataset.columns.slice(0, 6).map((c) => c.name) }) };
  const axis = x ?? (type === "line" || type === "area" ? (first.date ?? first.category) : (first.category ?? first.date)) ?? dataset.columns[0];
  const base = { type, filters, x: axis?.name ?? null, grain: axis && isDate(axis) ? (draft.grain ?? first.grain) : null };
  if (type === "pie") {
    const whole = metrics[0]!.agg === "sum" || metrics[0]!.agg === "count" ? metrics[0]! : { agg: "count" as const, column: null };
    return { ...base, metrics: [whole] };
  }
  return { ...base, metrics, series: draft.series ?? null, stacked: draft.stacked ?? true, sort: draft.sort ?? null, limit: draft.limit ?? null };
}

function suggestName(draft: Draft): string {
  const value = draft.metrics?.[0] ? metricLabel(draft.metrics[0]) : "";
  if (draft.type === "scatter") return `${draft.y ?? ""} and ${draft.x ?? ""}`;
  if (draft.type === "histogram") return `Distribution of ${draft.x ?? ""}`;
  if (draft.type === "kpi") return value;
  if (draft.type === "table" && !draft.x) return "Rows";
  return `${value} by ${draft.grain ? GRAINS[draft.grain].toLowerCase() : draft.x}${draft.series ? ` and ${draft.series}` : ""}`;
}

function Builder({ dataset, chart, onDataset }: { dataset: DatasetDetail; chart?: Chart; onDataset: (id: string) => void }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const notify = useNotify();
  const given = useLocation().state as { spec?: ChartSpec; name?: string } | null;
  const canEdit = ws.can("analyst");
  const [draft, setDraft] = useState<Draft>(() => chart?.spec ?? given?.spec ?? firstDraft(dataset));
  const [name, setName] = useState(chart?.name ?? given?.name ?? "");
  const [changed, setChanged] = useState(false);
  const [dialog, setDialog] = useState<"dashboard" | "delete">();
  useUnsavedWarning(changed && canEdit);
  const set = (change: Partial<Draft>) => {
    setDraft((old) => ({ ...old, ...change }));
    setChanged(true);
  };
  const spec = { ...draft, filters: usable(draft.filters ?? []) };
  const settled = useSettled(spec, 250);
  const data = useQuery({
    queryKey: [ws.id, "chart-data", dataset.id, dataset.processed_at, settled],
    queryFn: ({ signal }) => api.post<ChartData>(ws.api(`/datasets/${dataset.id}/chart-data`), settled, signal),
    placeholderData: keepPreviousData,
  });
  const shownName = name || suggestName(draft);

  const store = async () => {
    const body = { name: shownName, dataset_id: dataset.id, spec };
    const saved = chart ? await api.put<Chart>(ws.api(`/charts/${chart.id}`), body) : await api.post<Chart>(ws.api("/charts"), body);
    setChanged(false);
    client.setQueryData([ws.id, "chart", saved.id], saved);
    void client.invalidateQueries({ queryKey: [ws.id, "charts"] });
    void client.invalidateQueries({ queryKey: [ws.id, "dashboard"] });
    void client.invalidateQueries({ queryKey: [ws.id, "overview"] });
    return saved;
  };
  const form = useSubmit(async () => {
    const saved = await store();
    notify.done("The chart was saved.");
    if (!chart) navigate(ws.to(`/charts/${saved.id}`), { replace: true });
  }, ["name"]);

  return (
    <>
      <PageHeader
        title={chart ? chart.name : "New chart"}
        actions={
          canEdit &&
          chart && (
            <>
              <Button icon={Plus} onClick={() => setDialog("dashboard")}>
                Add to dashboard
              </Button>
              <Button icon={Trash2} onClick={() => setDialog("delete")}>
                Delete
              </Button>
            </>
          )
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-[21rem_minmax(0,1fr)]">
        {canEdit && (
          <form onSubmit={form.onSubmit} aria-label="Chart settings" className="card order-2 space-y-4 p-4 lg:order-1">
            {form.error && <Note tone="bad">{form.error}</Note>}
            <Input label="Name" maxLength={200} value={name} placeholder={suggestName(draft)} error={form.errorOf("name")} onChange={(e) => { setName(e.target.value); setChanged(true); }} />
            <DatasetSelect value={dataset.id} onChange={onDataset} disabled={!!chart} />
            <Select label="Kind of chart" value={draft.type} options={options(CHARTS)} onChange={(e) => { setDraft(changeType(draft, e.target.value as ChartSpec["type"], dataset)); setChanged(true); }} />
            <SpecFields draft={draft} dataset={dataset} set={set} />
            <FilterEditor dataset={dataset} value={draft.filters ?? []} onChange={(filters) => set({ filters })} />
            <Button type="submit" look="primary" busy={form.busy} className="w-full" disabled={data.isError}>
              {chart ? "Save changes" : "Save chart"}
            </Button>
          </form>
        )}
        <section className={`card order-1 min-w-0 p-4 sm:p-5 lg:order-2 ${canEdit ? "" : "lg:col-span-2"}`} aria-label="Preview" aria-busy={data.isFetching}>
          <h2 className="text-lg">{shownName}</h2>
          {data.isError ? (
            <div className="mt-3">
              <Failure error={data.error} />
            </div>
          ) : data.data ? (
            <ChartPanel data={data.data} name={shownName} height={440} stale={data.isPlaceholderData} onExport={() => void download(ws.api(`/datasets/${dataset.id}/chart-data.csv`), spec).catch(notify.failed)} />
          ) : (
            <Loading text="Calculating…" />
          )}
          {data.data?.filters && <p className="mt-1 text-[0.88rem] text-muted">Filters: {data.data.filters}</p>}
        </section>
      </div>
      {dialog === "dashboard" && chart && <DashboardDialog beforeAdd={changed ? store : undefined} chart={chart} onClose={() => setDialog(undefined)} />}
      {dialog === "delete" && chart && (
        <Confirm
          title="Delete chart"
          action="Delete chart"
          onClose={() => setDialog(undefined)}
          onConfirm={async () => {
            await api.delete(ws.api(`/charts/${chart.id}`));
            setChanged(false);
            void client.invalidateQueries({ queryKey: [ws.id] });
            navigate(ws.to("/charts"));
            notify.done("The chart was deleted.");
          }}
        >
          “{chart.name}” will also disappear from every dashboard that shows it. Finished reports stay as they are.
        </Confirm>
      )}
    </>
  );
}

function SpecFields({ draft, dataset, set }: { draft: Draft; dataset: DatasetDetail; set: (change: Partial<Draft>) => void }) {
  const { columns } = dataset;
  const numbers = names(columns.filter(isNumber));
  const groups = names(columns.filter((c) => !isDate(c)));
  const metrics = draft.metrics ?? [];
  const setMetric = (index: number, metric: Metric) => set({ metrics: metrics.map((old, i) => (i === index ? metric : old)) });
  const metric = (index: number, only?: Metric["agg"][]) => metrics[index] && <MetricPicker columns={columns} value={metrics[index]} onChange={(m) => setMetric(index, m)} only={only} />;
  const axis = (label: string) => {
    const x = columns.find((c) => c.name === draft.x);
    return (
      <div className="grid grid-cols-2 gap-2">
        <Select label={label} value={draft.x ?? ""} options={names(columns)} onChange={(e) => {
          const next = columns.find((c) => c.name === e.target.value);
          set({ x: e.target.value, grain: next && isDate(next) ? (draft.grain ?? defaults(columns).grain) : null, ...(draft.series === e.target.value && { series: null }) });
        }} />
        {x && isDate(x) && <Select label="Period" value={draft.grain ?? "month"} options={options(GRAINS)} onChange={(e) => set({ grain: e.target.value as Grain })} />}
      </div>
    );
  };

  if (draft.type === "scatter")
    return (
      <>
        <Select label="Horizontal axis" value={draft.x ?? ""} placeholder="Choose…" options={numbers} onChange={(e) => set({ x: e.target.value })} />
        <Select label="Vertical axis" value={draft.y ?? ""} placeholder="Choose…" options={numbers} onChange={(e) => set({ y: e.target.value })} />
        <Select label="Colour by" value={draft.series ?? ""} placeholder="One colour" options={groups} onChange={(e) => set({ series: e.target.value || null })} />
      </>
    );
  if (draft.type === "histogram")
    return (
      <>
        <Select label="Number column" value={draft.x ?? ""} placeholder="Choose…" options={numbers} onChange={(e) => set({ x: e.target.value })} />
        <Input label="Number of bars" type="number" min={2} max={100} value={draft.bins ?? 20} onChange={(e) => set({ bins: Math.min(100, Math.max(2, Number(e.target.value) || 2)) })} />
      </>
    );
  if (draft.type === "kpi") {
    const dates = names(columns.filter(isDate));
    return (
      <>
        {metric(0)}
        {!!dates.length && (
          <div className="grid grid-cols-2 gap-2">
            <Select label="Compare over" value={draft.compare?.date_column ?? ""} placeholder="All rows, no comparison" options={dates} onChange={(e) => set({ compare: e.target.value ? { date_column: e.target.value, grain: draft.compare?.grain ?? defaults(columns).grain } : null })} />
            {draft.compare && <Select label="Period" value={draft.compare.grain} options={options(GRAINS)} onChange={(e) => set({ compare: { ...draft.compare!, grain: e.target.value as Grain } })} />}
          </div>
        )}
      </>
    );
  }
  if (draft.type === "table") {
    const grouped = !!draft.x;
    const chosen = draft.columns ?? [];
    return (
      <>
        <Select
          label="Content"
          value={grouped ? "groups" : "rows"}
          options={[
            { value: "rows", label: "Rows of the dataset" },
            { value: "groups", label: "Calculated values per group" },
          ]}
          onChange={(e) => {
            const first = defaults(columns);
            const x = first.category ?? first.date ?? columns[0];
            if (e.target.value === "groups") set({ columns: [], x: x?.name ?? null, grain: x && isDate(x) ? first.grain : null, metrics: metrics.length ? metrics : [first.metric] });
            else set({ x: null, grain: null, metrics: [], columns: columns.slice(0, 6).map((c) => c.name) });
          }}
        />
        {grouped ? (
          <>
            {axis("Group by")}
            <MetricList metrics={metrics} metric={metric} set={set} columns={dataset} />
          </>
        ) : (
          <fieldset>
            <legend className="mb-1 text-[0.9rem] font-medium">Columns</legend>
            <div className="max-h-56 space-y-1 overflow-auto">
              {columns.map((c) => (
                <Checkbox key={c.name} label={c.name} checked={chosen.includes(c.name)} disabled={chosen.length === 1 && chosen[0] === c.name} onChange={(e) => set({ columns: e.target.checked ? [...chosen, c.name] : chosen.filter((n) => n !== c.name) })} />
              ))}
            </div>
          </fieldset>
        )}
        <Limit draft={draft} set={set} />
      </>
    );
  }
  if (draft.type === "pie")
    return (
      <>
        {axis("Parts")}
        {metric(0, ["sum", "count"])}
      </>
    );
  const x = columns.find((c) => c.name === draft.x);
  const additive = metrics[0]?.agg === "sum" || metrics[0]?.agg === "count";
  return (
    <>
      {axis(draft.type === "bar" ? "Categories" : "Horizontal axis")}
      <MetricList metrics={metrics} metric={metric} set={set} columns={dataset} single={!!draft.series} />
      <Select label="Split into groups" value={draft.series ?? ""} placeholder="No groups" options={groups.filter((g) => g.value !== draft.x)} onChange={(e) => set({ series: e.target.value || null, ...(e.target.value && { metrics: metrics.slice(0, 1) }) })} />
      {draft.series && additive && draft.type !== "line" && <Checkbox label="Stack the groups on top of each other" checked={draft.stacked ?? true} onChange={(e) => set({ stacked: e.target.checked })} />}
      {x && !isDate(x) && (
        <Select
          label="Order"
          value={draft.sort ?? ""}
          placeholder="Automatic"
          options={[
            { value: "value_desc", label: "Largest first" },
            { value: "value_asc", label: "Smallest first" },
            { value: "x_asc", label: "By name, A to Z" },
            { value: "x_desc", label: "By name, Z to A" },
          ]}
          onChange={(e) => set({ sort: (e.target.value || null) as ChartSpec["sort"] })}
        />
      )}
      {x && !isDate(x) && <Limit draft={draft} set={set} />}
    </>
  );
}

function Limit({ draft, set }: { draft: Draft; set: (change: Partial<Draft>) => void }) {
  return (
    <Input
      label="Show at most"
      type="number"
      min={1}
      max={1000}
      placeholder={draft.type === "bar" ? "25" : draft.type === "table" ? "100" : "200"}
      value={draft.limit ?? ""}
      onChange={(e) => set({ limit: e.target.value ? Math.min(1000, Math.max(1, Math.round(Number(e.target.value)))) : null })}
    />
  );
}

function MetricList({ metrics, metric, set, columns, single = false }: { metrics: Metric[]; metric: (index: number) => React.ReactNode; set: (change: Partial<Draft>) => void; columns: DatasetDetail; single?: boolean }) {
  return (
    <div className="space-y-2">
      {metrics.map((_, index) => (
        <div key={index} className="flex items-end gap-1">
          <div className="min-w-0 grow">{metric(index)}</div>
          {metrics.length > 1 && <IconButton label={`Remove value ${index + 1}`} icon={X} onClick={() => set({ metrics: metrics.filter((_, i) => i !== index) })} />}
        </div>
      ))}
      {!single && metrics.length < 6 && (
        <Button small icon={Plus} onClick={() => set({ metrics: [...metrics, defaults(columns.columns).metric] })}>
          Add value
        </Button>
      )}
    </div>
  );
}

function DashboardDialog({ chart, beforeAdd, onClose }: { chart: Chart; beforeAdd?: () => Promise<unknown>; onClose: () => void }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const list = useQuery({ queryKey: [ws.id, "dashboards"], queryFn: ({ signal }) => api.get<DashboardRef[]>(ws.api("/dashboards"), signal) });
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const isNew = target === "new" || list.data?.length === 0;
  const form = useSubmit(async () => {
    await beforeAdd?.();
    const dashboard = isNew
      ? await api.post<Dashboard>(ws.api("/dashboards"), { name, description: "" })
      : await api.get<Dashboard>(ws.api(`/dashboards/${target}`));
    await api.put(ws.api(`/dashboards/${dashboard.id}`), addChart(dashboard, chart));
    await client.invalidateQueries({ queryKey: [ws.id] });
    navigate(ws.to(`/dashboards/${dashboard.id}`));
  }, ["name"]);
  return (
    <Dialog title="Add to dashboard" onClose={onClose}>
      {list.isPending ? (
        <Loading />
      ) : list.isError ? (
        <Failure error={list.error} />
      ) : (
        <form onSubmit={form.onSubmit} className="space-y-4">
          {form.error && <Note tone="bad">{form.error}</Note>}
          {!!list.data.length && (
            <Select label="Dashboard" required value={target} placeholder="Choose…" options={[...list.data.map((d) => ({ value: d.id, label: d.name })), { value: "new", label: "New dashboard…" }]} onChange={(e) => setTarget(e.target.value)} />
          )}
          {isNew && <Input label="Name of the new dashboard" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} error={form.errorOf("name")} />}
          <div className="flex justify-end gap-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" look="primary" busy={form.busy}>
              Add chart
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

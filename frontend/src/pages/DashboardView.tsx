import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Copy, GripVertical, Maximize2, Minimize2, Move as MoveIcon, Pencil, Plus, StretchHorizontal, StretchVertical, Trash2, X,
  type LucideIcon,
} from "lucide-react";
import { useMemo, useRef, useState, type ReactNode } from "react";
import GridLayout, { useContainerWidth, type Layout } from "react-grid-layout";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api, download } from "~/api/client";
import type { ChartData, Dashboard, DashboardFilters, WidgetData } from "~/api/types";
import { ChartPanel } from "~/charts/ChartPanel";
import { COLUMNS, compact, place, rearrange, sizeFor, toBody, type Move, type Tile } from "~/lib/dashboards";
import { useSettled, useTitle, useUnsavedWarning } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { useCharts } from "~/pages/Charts";
import { CHARTS } from "~/spec/labels";
import { FilterEditor, usable, useDataset } from "~/spec/pickers";
import { Button, Empty, Failure, IconButton, LinkButton, Loading, Note, PageHeader } from "~/ui/basics";
import { Input, TextArea } from "~/ui/forms";
import { Confirm, Dialog, useNotify } from "~/ui/overlays";

type Placed = Tile & { key: string; widgetId?: string };
const ROW = 44;
const GAP = 14;

export function DashboardView() {
  const ws = useWorkspace();
  const { dashboardId = "" } = useParams();
  const query = useQuery({
    queryKey: [ws.id, "dashboard", dashboardId],
    queryFn: ({ signal }) => api.get<Dashboard>(ws.api(`/dashboards/${dashboardId}`), signal),
  });
  useTitle(query.data?.name);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  return <Board key={dashboardId} dashboard={query.data} />;
}

const tilesOf = (dashboard: Dashboard): Placed[] => dashboard.widgets.map(({ id, chart, x, y, w, h }) => ({ key: id, widgetId: id, chart, x, y, w, h }));
const cleanFilters = (f: DashboardFilters): DashboardFilters => ({
  date_from: f.date_from || null,
  date_to: f.date_to || null,
  datasets: Object.fromEntries(Object.entries(f.datasets ?? {}).map(([id, list]) => [id, usable(list)] as const).filter(([, list]) => list.length)),
});

function Board({ dashboard }: { dashboard: Dashboard }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const notify = useNotify();
  const canEdit = ws.can("analyst");
  const [params, setParams] = useSearchParams();
  const [editing, setEditing] = useState(canEdit && params.has("edit"));
  const [name, setName] = useState(dashboard.name);
  const [description, setDescription] = useState(dashboard.description);
  const [tiles, setTiles] = useState<Placed[]>(() => tilesOf(dashboard));
  const [filters, setFilters] = useState<DashboardFilters>(dashboard.filters);
  const [dialog, setDialog] = useState<"add" | "delete" | "filters">();
  const added = useRef(0);
  const shown = editing ? tiles : tilesOf(dashboard);

  const active = useSettled(cleanFilters(filters));
  const data = useQuery({
    queryKey: [ws.id, "dashboard", dashboard.id, "data", dashboard.updated_at, active],
    enabled: dashboard.widgets.length > 0,
    queryFn: ({ signal }) => api.post<Record<string, WidgetData>>(ws.api(`/dashboards/${dashboard.id}/data`), { filters: active }, signal),
    placeholderData: keepPreviousData,
  });
  const filtersChanged = JSON.stringify(cleanFilters(filters)) !== JSON.stringify(cleanFilters(dashboard.filters));
  useUnsavedWarning(editing);

  const save = useMutation({
    mutationFn: () => api.put<Dashboard>(ws.api(`/dashboards/${dashboard.id}`), toBody({ name, description }, editing ? tiles : tilesOf(dashboard), cleanFilters(filters))),
    onSuccess: (saved) => {
      client.setQueryData([ws.id, "dashboard", dashboard.id], saved);
      void client.invalidateQueries({ queryKey: [ws.id, "dashboards"] });
      void client.invalidateQueries({ queryKey: [ws.id, "charts"] });
      void client.invalidateQueries({ queryKey: [ws.id, "overview"] });
      stopEditing();
      notify.done("The dashboard was saved.");
    },
    onError: notify.failed,
  });
  const stopEditing = () => {
    setEditing(false);
    if (params.has("edit")) setParams({}, { replace: true });
  };
  const startEditing = () => {
    setName(dashboard.name);
    setDescription(dashboard.description);
    setTiles(tilesOf(dashboard));
    setEditing(true);
  };
  const duplicate = useMutation({
    mutationFn: () => api.post<Dashboard>(ws.api(`/dashboards/${dashboard.id}/duplicate`)),
    onSuccess: (copy) => {
      void client.invalidateQueries({ queryKey: [ws.id, "dashboards"] });
      navigate(ws.to(`/dashboards/${copy.id}`));
      notify.done("This is the copy.");
    },
    onError: notify.failed,
  });

  return (
    <>
      <PageHeader
        title={editing ? "Edit dashboard" : dashboard.name}
        actions={
          canEdit &&
          (editing ? (
            <>
              <Button icon={Plus} onClick={() => setDialog("add")}>
                Add charts
              </Button>
              <Button
                onClick={() => {
                  setFilters(dashboard.filters);
                  stopEditing();
                }}
              >
                Discard changes
              </Button>
              <Button look="primary" busy={save.isPending} disabled={!name.trim()} onClick={() => save.mutate()}>
                Save dashboard
              </Button>
            </>
          ) : (
            <>
              <Button icon={Pencil} onClick={startEditing}>
                Edit
              </Button>
              <Button icon={Copy} busy={duplicate.isPending} onClick={() => duplicate.mutate()}>
                Duplicate
              </Button>
              <Button icon={Trash2} onClick={() => setDialog("delete")}>
                Delete
              </Button>
            </>
          ))
        }
      >
        {!editing && dashboard.description}
      </PageHeader>
      {editing && (
        <div className="mb-4 grid gap-3 md:grid-cols-2">
          <Input label="Name" required maxLength={200} value={name} error={name.trim() ? null : "Give the dashboard a name."} onChange={(e) => setName(e.target.value)} />
          <TextArea label="Description" rows={1} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>
      )}
      {!!shown.length && (
        <FilterRow
          filters={filters}
          onChange={setFilters}
          onMore={() => setDialog("filters")}
          extra={
            filtersChanged &&
            !editing && (
              <>
                <Button small look="quiet" onClick={() => setFilters(dashboard.filters)}>
                  Reset
                </Button>
                {canEdit && (
                  <Button small busy={save.isPending} onClick={() => save.mutate()}>
                    Save filters for everyone
                  </Button>
                )}
              </>
            )
          }
        />
      )}
      {data.isError && (
        <div className="mb-4">
          <Failure error={data.error} retry={() => void data.refetch()} />
        </div>
      )}
      {shown.length ? (
        <Grid
          tiles={shown}
          editing={editing}
          onChange={setTiles}
          render={(tile) => <TileChart tile={tile} result={tile.widgetId ? data.data?.[tile.widgetId] : undefined} stale={data.isPlaceholderData} editing={editing} />}
        />
      ) : (
        <Empty
          title="This dashboard is empty"
          action={
            canEdit && (
              <Button
                look="primary"
                icon={Plus}
                onClick={() => {
                  if (!editing) startEditing();
                  setDialog("add");
                }}
              >
                Add charts
              </Button>
            )
          }
        >
          Add saved charts and arrange them as you like.
        </Empty>
      )}
      {dialog === "add" && (
        <AddCharts
          used={tiles.map((t) => t.chart.id)}
          onClose={() => setDialog(undefined)}
          onAdd={(charts) => {
            setTiles((old) =>
              charts.reduce<Placed[]>((all, chart) => [...all, { key: `new-${added.current++}`, chart, ...place(all, sizeFor(chart.spec.type)) }], old),
            );
            setDialog(undefined);
          }}
        />
      )}
      {dialog === "filters" && <DatasetFilters tiles={shown} filters={filters} onChange={setFilters} onClose={() => setDialog(undefined)} />}
      {dialog === "delete" && (
        <Confirm
          title="Delete dashboard"
          action="Delete dashboard"
          onClose={() => setDialog(undefined)}
          onConfirm={async () => {
            await api.delete(ws.api(`/dashboards/${dashboard.id}`));
            navigate(ws.to("/dashboards"));
            void client.invalidateQueries({ queryKey: [ws.id, "dashboards"] });
            void client.invalidateQueries({ queryKey: [ws.id, "overview"] });
            notify.done("The dashboard was deleted.");
          }}
        >
          “{dashboard.name}” will be deleted for everybody in this workspace. Its charts stay in the chart library.
        </Confirm>
      )}
    </>
  );
}

function FilterRow({ filters, onChange, onMore, extra }: { filters: DashboardFilters; onChange: (filters: DashboardFilters) => void; onMore: () => void; extra: ReactNode }) {
  const count = Object.values(cleanFilters(filters).datasets ?? {}).reduce((sum, list) => sum + list.length, 0);
  const wrong = !!filters.date_from && !!filters.date_to && filters.date_from > filters.date_to;
  return (
    <div className="mb-4 flex flex-wrap items-end gap-3" role="group" aria-label="Filters for all charts">
      <div className="w-40">
        <Input label="From" type="date" value={filters.date_from ?? ""} error={wrong ? "After the end" : null} onChange={(e) => onChange({ ...filters, date_from: e.target.value || null })} />
      </div>
      <div className="w-40">
        <Input label="To" type="date" value={filters.date_to ?? ""} onChange={(e) => onChange({ ...filters, date_to: e.target.value || null })} />
      </div>
      <Button onClick={onMore}>More filters{count ? ` (${count})` : ""}</Button>
      {extra}
    </div>
  );
}

function DatasetFilters({ tiles, filters, onChange, onClose }: { tiles: Placed[]; filters: DashboardFilters; onChange: (filters: DashboardFilters) => void; onClose: () => void }) {
  const ids = [...new Set(tiles.map((t) => t.chart.dataset_id))];
  return (
    <Dialog title="Filters for all charts" onClose={onClose} wide>
      <div className="space-y-6">
        {ids.map((id) => (
          <OneDataset key={id} id={id} filters={filters} onChange={onChange} />
        ))}
        <div className="flex justify-end">
          <Button look="primary" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function OneDataset({ id, filters, onChange }: { id: string; filters: DashboardFilters; onChange: (filters: DashboardFilters) => void }) {
  const dataset = useDataset(id);
  if (dataset.isError) return <Failure error={dataset.error} />;
  if (!dataset.data) return <Loading />;
  return (
    <div>
      <h3 className="mb-2">{dataset.data.name}</h3>
      <FilterEditor dataset={dataset.data} value={filters.datasets?.[id] ?? []} onChange={(list) => onChange({ ...filters, datasets: { ...filters.datasets, [id]: list } })} />
    </div>
  );
}

const MOVES: [Move, string, LucideIcon][] = [
  ["left", "Move left", ArrowLeft],
  ["right", "Move right", ArrowRight],
  ["up", "Move up", ArrowUp],
  ["down", "Move down", ArrowDown],
  ["wider", "Make wider", StretchHorizontal],
  ["narrower", "Make narrower", Minimize2],
  ["taller", "Make taller", StretchVertical],
  ["shorter", "Make shorter", Maximize2],
];

function Grid({ tiles, editing, onChange, render }: { tiles: Placed[]; editing: boolean; onChange: (tiles: Placed[]) => void; render: (tile: Placed) => ReactNode }) {
  const { width, containerRef, mounted } = useContainerWidth();
  const [arranging, setArranging] = useState<string>();
  const ws = useWorkspace();
  const layout = useMemo(() => tiles.map(({ key, x, y, w, h }) => ({ i: key, x, y, w, h, minW: 2, minH: 2 })), [tiles]);
  const narrow = mounted && width < 700;

  const frame = (tile: Placed, index: number) => (
    <article className="card flex h-full flex-col overflow-hidden p-3.5" aria-label={tile.chart.name}>
      <header className="mb-1 flex items-start gap-1">
        {editing && !narrow && (
          <span className="drag-handle -ml-1.5 grid h-7 w-6 shrink-0 cursor-grab touch-none place-items-center text-muted" title="Drag to move">
            <GripVertical size={17} aria-hidden />
          </span>
        )}
        <h2 className={`min-w-0 grow truncate pt-0.5 text-[0.98rem] ${editing || tile.chart.spec.type === "kpi" ? "" : "pr-20"}`} title={tile.chart.name}>
          {editing ? tile.chart.name : <Link className="hover:underline" to={ws.to(`/charts/${tile.chart.id}`)}>{tile.chart.name}</Link>}
        </h2>
        {editing && (
          <span className="-mt-1 -mr-1.5 flex">
            {!narrow && <IconButton label={`Move or resize ${tile.chart.name} with buttons`} icon={MoveIcon} aria-expanded={arranging === tile.key} onClick={() => setArranging(arranging === tile.key ? undefined : tile.key)} />}
            <IconButton label={`Remove ${tile.chart.name}`} icon={X} onClick={() => onChange(compact(tiles.filter((t) => t.key !== tile.key)))} />
          </span>
        )}
      </header>
      {editing && arranging === tile.key && !narrow && (
        <div className="mb-1 flex flex-wrap rounded-lg bg-canvas" role="group" aria-label={`Position and size of ${tile.chart.name}`}>
          {MOVES.map(([move, label, icon]) => (
            <IconButton key={move} label={label} icon={icon} onClick={() => onChange(rearrange(tiles, index, move))} />
          ))}
        </div>
      )}
      <div className="min-h-0 grow">{render(tile)}</div>
    </article>
  );

  return (
    <div ref={containerRef}>
      {editing && narrow && (
        <div className="mb-3">
          <Note>Charts can be moved and resized on a wider screen.</Note>
        </div>
      )}
      {mounted && narrow && (
        <div className="space-y-3.5">
          {tiles
            .map((tile, index) => ({ tile, index }))
            .sort((a, b) => a.tile.y - b.tile.y || a.tile.x - b.tile.x)
            .map(({ tile, index }) => (
              <div key={tile.key} style={{ height: tile.chart.spec.type === "kpi" ? 200 : 370 }}>
                {frame(tile, index)}
              </div>
            ))}
        </div>
      )}
      {mounted && !narrow && (
        <GridLayout
          width={width}
          layout={layout}
          gridConfig={{ cols: COLUMNS, rowHeight: ROW, margin: [GAP, GAP], containerPadding: [0, 0] }}
          dragConfig={{ enabled: editing, handle: ".drag-handle" }}
          resizeConfig={{ enabled: editing, handles: ["se"] }}
          onLayoutChange={(next: Layout) => {
            if (!editing) return;
            const at = new Map(next.map((item) => [item.i, item]));
            const moved = tiles.map((tile) => {
              const item = at.get(tile.key);
              return item ? { ...tile, x: item.x, y: item.y, w: item.w, h: item.h } : tile;
            });
            if (moved.some((tile, i) => tile.x !== tiles[i]!.x || tile.y !== tiles[i]!.y || tile.w !== tiles[i]!.w || tile.h !== tiles[i]!.h)) onChange(moved);
          }}
        >
          {tiles.map((tile, index) => (
            <div key={tile.key}>{frame(tile, index)}</div>
          ))}
        </GridLayout>
      )}
    </div>
  );
}

function TileChart({ tile, result, stale, editing }: { tile: Placed; result?: WidgetData; stale: boolean; editing: boolean }) {
  const ws = useWorkspace();
  const notify = useNotify();
  const { chart } = tile;
  // A chart that was just added is not part of the saved dashboard yet, so it is calculated on its own.
  const own = useQuery({
    queryKey: [ws.id, "chart-data", chart.dataset_id, chart.updated_at, chart.spec],
    enabled: !tile.widgetId,
    queryFn: ({ signal }) => api.post<ChartData>(ws.api(`/datasets/${chart.dataset_id}/chart-data`), chart.spec, signal),
  });
  const data = tile.widgetId ? result?.data : own.data;
  const error = tile.widgetId ? result?.error : own.error?.message;
  if (error) return <Note tone="bad">{error}</Note>;
  if (!data) return <Loading />;
  const save = () => void download(ws.api(`/datasets/${chart.dataset_id}/chart-data.csv`), result?.spec ?? chart.spec).catch(notify.failed);
  return <ChartPanel data={data} name={chart.name} height="fill" stale={stale} switchable={!editing} onExport={editing || chart.spec.type === "kpi" ? undefined : save} showNotes={chart.spec.type !== "kpi" || !!result?.data?.notes?.[0]?.includes("filter")} />;
}

function AddCharts({ used, onAdd, onClose }: { used: string[]; onAdd: (charts: Tile["chart"][]) => void; onClose: () => void }) {
  const ws = useWorkspace();
  const charts = useCharts();
  const [chosen, setChosen] = useState<string[]>([]);
  return (
    <Dialog title="Add charts" onClose={onClose}>
      {charts.isPending ? (
        <Loading />
      ) : charts.isError ? (
        <Failure error={charts.error} />
      ) : !charts.data.length ? (
        <div className="space-y-4">
          <p>There are no saved charts yet. Create one first, then add it here.</p>
          <LinkButton look="primary" to={ws.to("/charts/new")}>
            Create chart
          </LinkButton>
        </div>
      ) : (
        <>
          <ul className="-mx-2 max-h-96 overflow-auto">
            {charts.data.map((chart) => (
              <li key={chart.id}>
                <label className="flex cursor-pointer items-start gap-3 rounded-md px-2 py-2 hover:bg-canvas">
                  <input type="checkbox" className="mt-1 size-4 accent-brand" checked={chosen.includes(chart.id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, chart.id] : chosen.filter((id) => id !== chart.id))} />
                  <span>
                    <span className="font-medium">{chart.name}</span>
                    <span className="block text-[0.88rem] text-muted">
                      {CHARTS[chart.spec.type]} from {chart.dataset_name}
                      {used.includes(chart.id) && ", already on this dashboard"}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <div className="mt-4 flex justify-end gap-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button look="primary" disabled={!chosen.length} onClick={() => onAdd(chosen.map((id) => charts.data.find((c) => c.id === id)!))}>
              {chosen.length ? `Add ${chosen.length}` : "Add"}
            </Button>
          </div>
        </>
      )}
    </Dialog>
  );
}

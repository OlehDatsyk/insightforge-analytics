import { useQueries, useQuery } from "@tanstack/react-query";
import { ArrowRight, Upload } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { api } from "~/api/client";
import type { ChartData, ChartSpec, DatasetDetail, Overview as Data } from "~/api/types";
import { ChartView } from "~/charts/ChartView";
import { AddDemo } from "~/pages/Datasets";
import { formatValue, plural, timeAgo } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useSession, useWorkspace } from "~/lib/session";
import { defaults } from "~/spec/labels";
import { useDataset } from "~/spec/pickers";
import { Empty, Failure, LinkButton, Loading, Note, PageHeader, Section, StatusBadge } from "~/ui/basics";

export function Overview() {
  const ws = useWorkspace();
  const { data: session } = useSession();
  useTitle("Overview");
  const overview = useQuery({
    queryKey: [ws.id, "overview"],
    queryFn: ({ signal }) => api.get<Data>(ws.api("/overview"), signal),
    refetchInterval: (query) => {
      const status = query.state.data?.datasets_by_status ?? {};
      const working = (status.queued ?? 0) + (status.processing ?? 0) + (query.state.data?.recent_reports.filter((r) => ["queued", "processing"].includes(r.status)).length ?? 0);
      return working ? 2000 : false;
    },
  });
  if (overview.isPending) return <Loading />;
  if (overview.isError) return <Failure error={overview.error} retry={() => void overview.refetch()} />;
  const data = overview.data;
  const working = (data.datasets_by_status.queued ?? 0) + (data.datasets_by_status.processing ?? 0);
  const failed = data.datasets_by_status.failed ?? 0;
  const newest = data.recent_datasets.find((d) => d.status === "ready");
  const canEdit = ws.can("analyst");

  if (!data.datasets)
    return (
      <>
        <PageHeader title={`Welcome, ${session?.user?.name ?? ""}`} />
        <Empty
          title="Start with a dataset"
          action={
            canEdit && (
              <>
                <LinkButton to={ws.to("/datasets?upload=1")} look="primary" icon={Upload}>
                  Upload a file
                </LinkButton>
                <AddDemo />
              </>
            )
          }
        >
          {canEdit
            ? "Upload a CSV or Excel file, or add the demo dataset with three years of invented shop orders to look around first."
            : "Nobody has uploaded a dataset to this workspace yet. You can look at data here as soon as an analyst adds some."}
        </Empty>
      </>
    );

  return (
    <>
      <PageHeader
        title={ws.name}
        actions={
          canEdit && (
            <LinkButton to={ws.to("/datasets?upload=1")} look="primary" icon={Upload}>
              Upload a file
            </LinkButton>
          )
        }
      />
      <div className="space-y-5">
        {!data.worker_running && working > 0 && <Note tone="warn">Files are waiting, but the background worker is not running. An administrator of the server has to start it.</Note>}
        <dl className="card grid grid-cols-2 divide-line sm:grid-cols-4 sm:divide-x">
          <Count to={ws.to("/datasets")} name="Datasets" value={data.datasets}>
            {working ? `${working} in processing` : failed ? `${failed} failed` : plural(data.rows, "row")}
          </Count>
          <Count to={ws.to("/charts")} name="Saved charts" value={data.charts} />
          <Count to={ws.to("/dashboards")} name="Dashboards" value={data.dashboards} />
          <Count to={ws.to("/reports")} name="Reports" value={data.reports} />
        </dl>
        {newest && <KeyNumbers datasetId={newest.id} />}
        <div className="grid gap-5 lg:grid-cols-2">
          <Recent title="Recent datasets" all={ws.to("/datasets")} empty="">
            {data.recent_datasets.map((d) => (
              <Item key={d.id} to={ws.to(`/datasets/${d.id}`)} name={d.name} when={d.created_at} extra={<StatusBadge status={d.status} />} />
            ))}
          </Recent>
          <Recent title="Recent analyses" all={ws.to("/explore")} empty="Nothing has been analysed yet.">
            {data.recent_analyses.map((a) => (
              <Item key={a.id} to={ws.to(`/explore?analysis=${a.id}`)} name={a.title} when={a.created_at} />
            ))}
          </Recent>
          <Recent title="Dashboards" all={ws.to("/dashboards")} empty="No dashboard has been saved yet.">
            {data.recent_dashboards.map((d) => (
              <Item key={d.id} to={ws.to(`/dashboards/${d.id}`)} name={d.name} when={d.updated_at} extra={<span className="text-muted">{plural(d.widget_count, "chart")}</span>} />
            ))}
          </Recent>
          <Recent title="Recent reports" all={ws.to("/reports")} empty="No report has been created yet.">
            {data.recent_reports.map((r) => (
              <Item key={r.id} to={ws.to(`/reports/${r.id}`)} name={r.name} when={r.created_at} extra={<StatusBadge status={r.status} />} />
            ))}
          </Recent>
        </div>
      </div>
    </>
  );
}

function Count({ to, name, value, children }: { to: string; name: string; value: number; children?: ReactNode }) {
  return (
    <div className="relative p-4 sm:p-5">
      <dt className="text-muted">
        <Link to={to} className="after:absolute after:inset-0 hover:text-ink">
          {name}
        </Link>
      </dt>
      <dd className="numbers text-2xl font-semibold">{formatValue(value, "integer")}</dd>
      {children && <dd className="text-[0.88rem] text-muted">{children}</dd>}
    </div>
  );
}

function Recent({ title, all, empty, children }: { title: string; all: string; empty: string; children: ReactNode[] }) {
  return (
    <Section
      title={title}
      actions={
        <Link to={all} className="link flex items-center gap-1 text-[0.9rem]" aria-label={`${title}: show all`}>
          Show all <ArrowRight size={15} aria-hidden />
        </Link>
      }
    >
      {children.length ? <ul className="-mx-2 divide-y divide-line">{children}</ul> : <p className="text-muted">{empty}</p>}
    </Section>
  );
}

function Item({ to, name, when, extra }: { to: string; name: string; when: string; extra?: ReactNode }) {
  return (
    <li>
      <Link to={to} className="flex items-center gap-3 rounded-md px-2 py-2 hover:bg-canvas">
        <span className="min-w-0 grow truncate font-medium">{name}</span>
        {extra}
        <span className="shrink-0 text-[0.88rem] text-muted">{timeAgo(when)}</span>
      </Link>
    </li>
  );
}

/** Up to three business numbers of the newest dataset: the latest complete period against the one before. */
function KeyNumbers({ datasetId }: { datasetId: string }) {
  const ws = useWorkspace();
  const dataset = useDataset(datasetId);
  const cards = dataset.data ? keyCards(dataset.data) : [];
  const results = useQueries({
    queries: cards.map((spec) => ({
      queryKey: [ws.id, "chart-data", datasetId, dataset.data?.processed_at, spec],
      queryFn: () => api.post<ChartData>(ws.api(`/datasets/${datasetId}/chart-data`), spec),
    })),
  });
  if (!dataset.data || !cards.length) return null;
  return (
    <Section
      title={dataset.data.name}
      actions={
        <LinkButton small to={ws.to(`/datasets/${datasetId}`)}>
          Open dataset
        </LinkButton>
      }
    >
      <div className="grid gap-x-8 gap-y-5 sm:grid-cols-2 lg:grid-cols-3">
        {results.map((result, index) => (
          <div key={index} className="min-h-28">
            {result.data ? <ChartView data={result.data} name="Key number" /> : result.isError ? <Failure error={result.error} /> : <Loading />}
          </div>
        ))}
      </div>
    </Section>
  );
}

function keyCards(dataset: DatasetDetail): Partial<ChartSpec>[] {
  const { measures, measure, date, grain } = defaults(dataset.columns);
  const compare = date ? { date_column: date.name, grain } : null;
  const first = measure ? [measure, ...measures.filter((m) => m !== measure)] : [];
  const chosen = first.slice(0, 2).map((m) => ({ agg: m.averaged ? ("mean" as const) : ("sum" as const), column: m.name }));
  return [...chosen, { agg: "count" as const, column: null }].map((metric) => ({ type: "kpi" as const, metrics: [metric], compare }));
}

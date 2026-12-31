import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileDown, FileText, Trash2 } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api, download } from "~/api/client";
import type { Report, ReportContent } from "~/api/types";
import { ChartPanel } from "~/charts/ChartPanel";
import { formatDateTime, plural } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { Badge, Button, Failure, Loading, Note, PageHeader, Section, StatusBadge } from "~/ui/basics";
import { DataTable } from "~/ui/DataTable";
import { Confirm, useNotify } from "~/ui/overlays";
import { ResultView, TextList } from "~/ui/ResultView";

export function ReportView() {
  const ws = useWorkspace();
  const { reportId = "" } = useParams();
  const client = useQueryClient();
  const navigate = useNavigate();
  const notify = useNotify();
  const [remove, setRemove] = useState(false);
  const query = useQuery({
    queryKey: [ws.id, "report", reportId],
    queryFn: ({ signal }) => api.get<Report>(ws.api(`/reports/${reportId}`), signal),
    refetchInterval: (q) => (["queued", "processing"].includes(q.state.data?.status ?? "") ? 1200 : false),
  });
  const save = useMutation({ mutationFn: (kind: "pdf" | "csv") => download(ws.api(`/reports/${reportId}/export.${kind}`)), onError: notify.failed });
  useTitle(query.data?.name);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const report = query.data;
  const busy = report.status === "queued" || report.status === "processing";
  return (
    <>
      <PageHeader
        title={report.name}
        badge={report.status !== "ready" && <StatusBadge status={report.status} />}
        actions={
          <>
            {report.content && (
              <>
                <Button look="primary" icon={FileDown} busy={save.isPending && save.variables === "pdf"} onClick={() => save.mutate("pdf")}>
                  Download PDF
                </Button>
                <Button icon={FileText} busy={save.isPending && save.variables === "csv"} onClick={() => save.mutate("csv")}>
                  Download CSV
                </Button>
              </>
            )}
            {ws.can("analyst") && (
              <Button icon={Trash2} onClick={() => setRemove(true)}>
                Delete
              </Button>
            )}
          </>
        }
      >
        Created {formatDateTime(report.created_at)}. The numbers are those of that moment.
      </PageHeader>
      {busy && (
        <div className="card p-6" role="status">
          <p className="mb-3 font-medium">The report is being calculated.</p>
          <progress className="w-full accent-brand" aria-label="Processing" />
        </div>
      )}
      {report.error && <Note tone="bad">{report.error}</Note>}
      {report.content && <Content content={report.content} />}
      {remove && (
        <Confirm
          title="Delete report"
          action="Delete report"
          onClose={() => setRemove(false)}
          onConfirm={async () => {
            await api.delete(ws.api(`/reports/${reportId}`));
            navigate(ws.to("/reports"));
            void client.invalidateQueries({ queryKey: [ws.id, "reports"] });
            void client.invalidateQueries({ queryKey: [ws.id, "overview"] });
            notify.done("The report was deleted.");
          }}
        >
          “{report.name}” will be deleted for everybody in this workspace. This cannot be undone.
        </Confirm>
      )}
    </>
  );
}

function Content({ content }: { content: ReportContent }) {
  const { dataset } = content;
  return (
    <div className="max-w-5xl space-y-5">
      <Section title="Executive summary" actions={content.summary.by_ai && <Badge tone="info">Written by AI</Badge>}>
        <p className="max-w-[75ch] text-[1.05rem] whitespace-pre-line">{content.summary.text}</p>
      </Section>
      <Section title="Dataset" actions={dataset.is_demo && <Badge>Demo data</Badge>}>
        <p className="max-w-[75ch]">
          {dataset.name} ({dataset.file}), {plural(dataset.rows, "row")} and {plural(dataset.columns, "column")}.{dataset.description && ` ${dataset.description}`}
        </p>
        {content.filters && <p className="mt-1">Filters: {content.filters}</p>}
      </Section>
      {content.results.map((result, index) => (
        <section key={index} className="card p-4 sm:p-5" aria-label={result.title}>
          <ResultView result={result} />
        </section>
      ))}
      {content.charts.map((chart, index) => (
        <Section key={index} title={chart.name}>
          <ChartPanel data={chart.data} name={chart.name} />
        </Section>
      ))}
      {content.ai && (
        <Section title="Interpretations and recommendations" actions={<Badge tone="info">Written by AI</Badge>}>
          <div className="space-y-4">
            <p className="text-muted">Written by {content.ai.source}. These are ideas, not facts from the data.</p>
            {!!content.ai.interpretations.length && <TextList items={content.ai.interpretations} />}
            {!!content.ai.recommendations.length && (
              <div>
                <h3 className="mb-1">Recommendations</h3>
                <TextList items={content.ai.recommendations} />
              </div>
            )}
          </div>
        </Section>
      )}
      <Section title="Columns of the dataset">
        <DataTable
          caption="Columns of the dataset"
          columns={[
            { key: "name", label: "Column", kind: "text" },
            { key: "type", label: "Type", kind: "text" },
            { key: "missing", label: "Missing", kind: "integer" },
            { key: "distinct", label: "Different values", kind: "integer" },
          ]}
          rows={content.columns}
        />
      </Section>
      <Section title="Limitations">
        <TextList items={content.limitations} />
      </Section>
    </div>
  );
}

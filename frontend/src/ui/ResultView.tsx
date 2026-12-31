import type { StepResult } from "~/api/types";
import { ChartPanel } from "~/charts/ChartPanel";
import { formatValue, plural } from "~/lib/format";
import { DataTable } from "./DataTable";

/** A calculated result. `brief` leaves out the texts that the page shows elsewhere. */
export function ResultView({ result, headingLevel = 2, brief = false }: { result: StepResult; headingLevel?: 2 | 3 | 4; brief?: boolean }) {
  const Heading = `h${headingLevel}` as "h2" | "h3" | "h4";
  const chartShowsAll = !!result.chart_data;
  return (
    <div className="space-y-4">
      <Heading className="text-lg">{result.title}</Heading>
      {!!result.facts.length && (
        <dl className="numbers flex flex-wrap gap-x-8 gap-y-3">
          {result.facts.map((fact) => (
            <div key={fact.label}>
              <dt className="text-[0.88rem] text-muted">{fact.label}</dt>
              <dd className="text-xl font-semibold">{formatValue(fact.value, fact.kind)}</dd>
            </div>
          ))}
        </dl>
      )}
      {!brief && !!result.observations.length && <TextList items={result.observations} />}
      {result.chart_data && <ChartPanel data={result.chart_data} name={result.title} height={chartHeight(result)} />}
      {result.table &&
        (chartShowsAll ? (
          <details>
            <summary className="link w-fit">All values</summary>
            <div className="mt-2">
              <DataTable columns={result.table.columns} rows={result.table.rows} caption={result.title} />
            </div>
          </details>
        ) : (
          <DataTable columns={result.table.columns} rows={result.table.rows} caption={result.title} />
        ))}
      {result.extra_table && (
        <div>
          <p className="mb-1.5 font-medium">{result.extra_table.title}</p>
          <DataTable columns={result.extra_table.columns} rows={result.extra_table.rows} caption={result.extra_table.title ?? result.title} />
        </div>
      )}
      <div className="space-y-1 border-t border-line pt-3 text-[0.9rem] text-muted">
        <p>
          {result.rows_used === result.rows_total ? `Calculated from all ${plural(result.rows_total, "row")}.` : `Calculated from ${formatValue(result.rows_used, "integer")} of ${plural(result.rows_total, "row")}.`}
          {result.filters && ` Filters: ${result.filters}.`} {result.method}
        </p>
        {!brief && result.limitations.map((text) => <p key={text}>{text}</p>)}
      </div>
    </div>
  );
}

export function TextList({ items }: { items: string[] }) {
  return (
    <ul className="max-w-[75ch] list-disc space-y-1 pl-5 marker:text-control">
      {items.map((text) => (
        <li key={text}>{text}</li>
      ))}
    </ul>
  );
}

function chartHeight({ chart_data: data }: StepResult) {
  return data && data.type === "bar" && data.x?.kind === "category" ? Math.min(460, 60 + data.rows.length * 34) : 320;
}

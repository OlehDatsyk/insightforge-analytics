import type { components } from "./schema";

type Schemas = components["schemas"];
export type Session = Schemas["SessionOut"];
export type WorkspaceRef = Schemas["WorkspaceRef"];
export type Role = WorkspaceRef["role"];
export type Dataset = Schemas["DatasetOut"];
export type DatasetDetail = Schemas["DatasetDetail"];
export type DatasetPage = Schemas["DatasetPage"];
export type DatasetOptions = Schemas["DatasetOptions"];
export type Column = Schemas["ColumnOut"];
export type Preview = Schemas["PreviewOut"];
export type Overview = Schemas["Overview"];
export type Analysis = Schemas["AnalysisOut"];
export type Chart = Schemas["ChartOut"];
export type ChartSpec = Schemas["ChartSpec"];
export type Metric = Schemas["Metric"];
export type Filter = Schemas["Filter"];
export type DashboardRef = Schemas["DashboardRef"];
export type Dashboard = Schemas["DashboardOut"];
export type DashboardFilters = Schemas["DashboardFilters"];
export type WidgetData = { data: ChartData | null; error: string | null; spec: ChartSpec | null };
export type ReportRef = Schemas["ReportRef"];
export type Report = Omit<Schemas["ReportOut"], "content"> & { content: ReportContent | null };
export type ReportOptions = Schemas["ReportOptions"];
export type ConversationRef = Schemas["ConversationRef"];
export type Conversation = Omit<Schemas["ConversationOut"], "messages"> & { messages: Message[] };
export type Message = Omit<Schemas["MessageOut"], "answer"> & { answer: Answer | null };
export type Member = Schemas["MemberOut"];
export type Invitation = Schemas["InvitationOut"];
export type AiSettings = Schemas["AiSettingsOut"];
export type Step = Schemas["AnalyzeIn"]["step"];
export type Op = Step["op"];
export type Grain = NonNullable<ChartSpec["grain"]>;
export type Aggregation = Metric["agg"];

/** How a value is written: 1,234 / 1,234.50 / 12.3% / text. */
export type Kind = "integer" | "decimal" | "number" | "percent" | "text" | "date";
export type Value = string | number | boolean | null;
export type Row = Record<string, Value>;
export type TableColumn = { key: string; label: string; kind: Kind };
export type Series = { key: string; label: string; kind: Kind };

export type Kpi = {
  label: string;
  value: Value;
  kind: Kind;
  period?: string;
  previous?: Value;
  previous_period?: string;
  change?: number | null;
  change_percent?: number | null;
  trend?: (number | null)[];
};

/** Result of a chart calculation, see backend/app/analytics/charts.py. */
export type ChartData = {
  type: ChartSpec["type"] | "forecast";
  x: { label: string; kind: "date" | "category" | "number" | "bin"; grain: Grain | null } | null;
  value_label?: string;
  series: Series[];
  rows: Row[];
  columns?: TableColumn[];
  notes?: string[];
  kpi?: Kpi | null;
  total?: number;
  stacked?: boolean;
  marks?: string[];
  band_label?: string;
  rows_total?: number;
  rows_matched?: number;
  filters?: string;
};

export type ResultTable = { title?: string; columns: TableColumn[]; rows: Row[] };

/** Result of an analysis step, see backend/app/analytics/engine.py. */
export type StepResult = {
  op: Op;
  title: string;
  facts: { label: string; value: Value; kind: Kind }[];
  table: ResultTable | null;
  extra_table: ResultTable | null;
  chart: ChartSpec | null;
  chart_data: ChartData | null;
  observations: string[];
  limitations: string[];
  method: string;
  rows_used: number;
  rows_total: number;
  filters: string;
};

export type Answer = {
  source: { kind: "ai" | "builtin"; provider: string | null; model: string | null };
  notice: string | null;
  understood: string | null;
  summary: string;
  results: StepResult[];
  observations: string[];
  interpretations: string[];
  recommendations: string[];
  limitations: string[];
  removed_sentences: number;
  explained_by_ai: boolean;
};

export type ReportContent = {
  title: string;
  created_at: string;
  dataset: { name: string; description: string; is_demo: boolean; file: string; rows: number; columns: number };
  filters: string;
  summary: { text: string; by_ai: boolean };
  results: StepResult[];
  charts: { name: string; data: ChartData }[];
  ai: { interpretations: string[]; recommendations: string[]; source: string } | null;
  columns: { name: string; type: string; missing: number; distinct: number }[];
  limitations: string[];
};

import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import { useSession, useSignedOutListener } from "~/lib/session";
import { ErrorBoundary } from "~/ui/ErrorBoundary";
import { Failure, Loading } from "~/ui/basics";
import { Landing } from "~/pages/Landing";
import { Invite, Login, Register } from "~/pages/Auth";
import { NotFound } from "~/pages/NotFound";
import { Shell } from "~/layout/Shell";

// Pages with charts are loaded when they are opened, so that the first page is small.
const page = <K extends string>(load: () => Promise<Record<K, () => ReactNode>>, name: K) =>
  lazy(async () => ({ default: (await load())[name] }));
const Overview = page(() => import("~/pages/Overview"), "Overview");
const Datasets = page(() => import("~/pages/Datasets"), "Datasets");
const DatasetView = page(() => import("~/pages/DatasetView"), "DatasetView");
const Explore = page(() => import("~/pages/Explore"), "Explore");
const Charts = page(() => import("~/pages/Charts"), "Charts");
const ChartBuilder = page(() => import("~/pages/ChartBuilder"), "ChartBuilder");
const Dashboards = page(() => import("~/pages/Dashboards"), "Dashboards");
const DashboardView = page(() => import("~/pages/DashboardView"), "DashboardView");
const Assistant = page(() => import("~/pages/Assistant"), "Assistant");
const Reports = page(() => import("~/pages/Reports"), "Reports");
const NewReport = page(() => import("~/pages/NewReport"), "NewReport");
const ReportView = page(() => import("~/pages/ReportView"), "ReportView");
const AccountSettings = page(() => import("~/pages/AccountSettings"), "AccountSettings");
const WorkspaceSettings = page(() => import("~/pages/WorkspaceSettings"), "WorkspaceSettings");

export function App() {
  const session = useSession();
  useSignedOutListener();
  if (session.isPending)
    return (
      <div className="grid min-h-dvh place-items-center">
        <Loading />
      </div>
    );
  if (session.isError)
    return (
      <div className="mx-auto max-w-lg p-6 pt-24">
        <Failure error={session.error} retry={() => void session.refetch()} />
      </div>
    );
  return (
    <ErrorBoundary>
      <Suspense fallback={<div className="p-8"><Loading /></div>}>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/invite" element={<Invite />} />
          <Route path="/app" element={<OpenWorkspace />} />
          <Route path="/w/:workspaceId" element={<SignedIn><Shell /></SignedIn>}>
            <Route index element={<Overview />} />
            <Route path="datasets" element={<Datasets />} />
            <Route path="datasets/:datasetId" element={<DatasetView />} />
            <Route path="explore" element={<Explore />} />
            <Route path="charts" element={<Charts />} />
            <Route path="charts/new" element={<ChartBuilder />} />
            <Route path="charts/:chartId" element={<ChartBuilder />} />
            <Route path="dashboards" element={<Dashboards />} />
            <Route path="dashboards/:dashboardId" element={<DashboardView />} />
            <Route path="assistant" element={<Assistant />} />
            <Route path="assistant/:conversationId" element={<Assistant />} />
            <Route path="reports" element={<Reports />} />
            <Route path="reports/new" element={<NewReport />} />
            <Route path="reports/:reportId" element={<ReportView />} />
            <Route path="account" element={<AccountSettings />} />
            <Route path="settings" element={<WorkspaceSettings />} />
            <Route path="*" element={<NotFound />} />
          </Route>
          <Route path="*" element={<NotFound />} />
        </Routes>
      </Suspense>
    </ErrorBoundary>
  );
}

function SignedIn({ children }: { children: ReactNode }) {
  const { data } = useSession();
  const { pathname, search } = useLocation();
  if (!data?.user) return <Navigate to={`/login?next=${encodeURIComponent(pathname + search)}`} replace />;
  return children;
}

const LAST = "insightforge.workspace";
export const rememberWorkspace = (id: string) => localStorage.setItem(LAST, id);

function OpenWorkspace() {
  const { data } = useSession();
  if (!data?.user) return <Navigate to="/login" replace />;
  const found = data.workspaces.find((w) => w.id === localStorage.getItem(LAST)) ?? data.workspaces[0];
  return <Navigate to={found ? `/w/${found.id}` : "/"} replace />;
}

import {
  BookOpenText, ChartColumn, Database, FileText, LayoutDashboard, LogOut, Menu, MessageSquareText, PanelsTopLeft, Settings, Telescope, UserRound, X,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate, useParams } from "react-router";
import { api } from "~/api/client";
import type { Session } from "~/api/types";
import { rememberWorkspace } from "~/App";
import { describeWorkspace, useSession, useSetSession, WorkspaceContext } from "~/lib/session";
import { NotFound } from "~/pages/NotFound";
import { IconButton } from "~/ui/basics";
import { Select } from "~/ui/forms";
import { Logo } from "~/ui/Logo";
import { useNotify } from "~/ui/overlays";

const MAIN: [string, string, LucideIcon][] = [
  ["", "Overview", LayoutDashboard],
  ["/datasets", "Datasets", Database],
  ["/explore", "Explore", Telescope],
  ["/charts", "Charts", ChartColumn],
  ["/dashboards", "Dashboards", PanelsTopLeft],
  ["/assistant", "Assistant", MessageSquareText],
  ["/reports", "Reports", FileText],
];
const SETTINGS: [string, string, LucideIcon][] = [
  ["/settings", "Workspace", Settings],
  ["/account", "Account", UserRound],
];

export function Shell() {
  const { workspaceId } = useParams();
  const { data: session } = useSession();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const ref = session?.workspaces.find((w) => w.id === workspaceId);

  useEffect(() => {
    if (ref) rememberWorkspace(ref.id);
  }, [ref]);
  useEffect(() => {
    window.scrollTo(0, 0);
    document.getElementById("main")?.focus({ preventScroll: true });
  }, [pathname]);

  if (!ref || !session) return <NotFound />;
  const workspace = describeWorkspace(ref);
  return (
    <WorkspaceContext value={workspace}>
      <a href="#main" className="sr-only z-50 rounded-lg bg-surface px-4 py-2 focus:not-sr-only focus:fixed focus:top-3 focus:left-3">
        Skip to content
      </a>
      <div className="lg:grid lg:min-h-dvh lg:grid-cols-[15.5rem_minmax(0,1fr)]">
        <div className="flex items-center justify-between bg-brand-dark px-4 py-2 lg:hidden">
          <Logo dark />
          <IconButton label={open ? "Close the menu" : "Open the menu"} aria-expanded={open} aria-controls="menu" icon={open ? X : Menu} className="text-white hover:bg-white/15 hover:text-white" onClick={() => setOpen(!open)} />
        </div>
        <aside id="menu" className={`${open ? "block" : "hidden"} bg-brand-dark text-white lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col lg:overflow-y-auto`}>
          <div className="hidden px-5 pt-5 pb-4 lg:block">
            <Logo dark />
          </div>
          <Switcher session={session} current={ref.id} />
          <nav aria-label="Main" className="px-3 py-2 lg:grow" onClick={() => setOpen(false)}>
            <Links items={MAIN} to={workspace.to} />
            <p className="mt-5 mb-1 px-3 text-[0.82rem] text-white/75">Settings</p>
            <Links items={SETTINGS} to={workspace.to} />
          </nav>
          <Person session={session} />
        </aside>
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[84rem] min-w-0 px-4 py-6 outline-none sm:px-7 lg:py-8">
          {session.server.demo_mode && (
            <p className="mb-5 flex items-start gap-2 rounded-lg border border-warn/20 bg-warn-soft px-3 py-2 text-[0.9rem] text-warn">
              <BookOpenText size={17} aria-hidden className="mt-0.5 shrink-0" />
              This is a public demo. Everything in it can be deleted at any time, so please do not upload real or personal data.
            </p>
          )}
          <Outlet />
        </main>
      </div>
    </WorkspaceContext>
  );
}

function Links({ items, to }: { items: [string, string, LucideIcon][]; to: (path: string) => string }) {
  return (
    <ul className="space-y-0.5">
      {items.map(([path, name, Icon]) => (
        <li key={path}>
          <NavLink
            to={to(path)}
            end={path === ""}
            className={({ isActive }) =>
              `flex min-h-10 items-center gap-3 rounded-lg px-3 focus-visible:outline-white ${isActive ? "bg-white/16 font-medium" : "text-white/88 hover:bg-white/9"}`
            }
          >
            <Icon size={18} aria-hidden />
            {name}
          </NavLink>
        </li>
      ))}
    </ul>
  );
}

function Switcher({ session, current }: { session: Session; current: string }) {
  const navigate = useNavigate();
  return (
    <div className="px-4 py-2 text-ink">
      {session.workspaces.length > 1 ? (
        <Select
          hideLabel
          label="Workspace"
          value={current}
          options={session.workspaces.map((w) => ({ value: w.id, label: w.name }))}
          onChange={(event) => navigate(`/w/${event.target.value}`)}
        />
      ) : (
        <p className="truncate rounded-lg bg-white/9 px-3 py-2 text-white" title="Workspace">
          {session.workspaces[0]?.name}
        </p>
      )}
    </div>
  );
}

function Person({ session }: { session: Session }) {
  const setSession = useSetSession();
  const notify = useNotify();
  const navigate = useNavigate();
  return (
    <div className="flex items-center justify-between gap-2 border-t border-white/15 px-5 py-3">
      <div className="min-w-0 text-[0.9rem]">
        <p className="truncate font-medium">{session.user?.name}</p>
        <p className="truncate text-white/75">{session.user?.email}</p>
      </div>
      <IconButton
        label="Sign out"
        icon={LogOut}
        className="text-white/88 hover:bg-white/15 hover:text-white"
        onClick={async () => {
          try {
            await api.post("/auth/logout");
            const next = await api.get<Session>("/session");
            navigate("/login");
            setSession(next);
          } catch (error) {
            notify.failed(error);
          }
        }}
      />
    </div>
  );
}

import { useTitle } from "~/lib/hooks";
import { useSession } from "~/lib/session";
import { LinkButton } from "~/ui/basics";
import { Logo } from "~/ui/Logo";

const STEPS = [
  ["Upload a file", "CSV, XLSX and XLS. Column names, types, dates, missing values and duplicates are found for you, and you can correct every guess."],
  ["Ask or explore", "Pick one of eleven analyses, or ask in plain English. You see which rows were used, which filters applied and how it was calculated."],
  ["Build dashboards", "Save charts, arrange them on a dashboard and filter all of them at once by date or by any column."],
  ["Share a report", "Create a report with a summary, charts, trends, unusual periods and limits. Download it as PDF or CSV."],
];

export function Landing() {
  useTitle(undefined);
  const { data: session } = useSession();
  const server = session?.server;
  const signedIn = !!session?.user;
  const open = server?.allow_registration;
  return (
    <div className="bg-surface">
      <header className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-4 sm:px-6">
        <Logo />
        <nav aria-label="Account" className="flex gap-2">
          {signedIn ? (
            <LinkButton to="/app" look="primary">
              Open the app
            </LinkButton>
          ) : (
            <>
              <LinkButton to="/login" look="quiet">
                Sign in
              </LinkButton>
              {open && (
                <LinkButton to="/register" look="primary" className="max-sm:hidden">
                  Create account
                </LinkButton>
              )}
            </>
          )}
        </nav>
      </header>
      <main>
        <section className="mx-auto max-w-6xl px-4 pt-12 pb-10 sm:px-6 sm:pt-20">
          <h1 className="max-w-3xl text-4xl sm:text-[3.4rem] sm:leading-[1.08]">Answers from your spreadsheets, with the working shown</h1>
          <p className="mt-5 max-w-[58ch] text-lg text-muted">
            Upload a CSV or Excel file and get statistics, charts, dashboards, reports and forecasts. Numbers are always calculated from your rows, never guessed by a language model.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            {signedIn ? (
              <LinkButton to="/app" look="primary">
                Open the app
              </LinkButton>
            ) : (
              <LinkButton to={open ? "/register" : "/login"} look="primary">
                {open ? "Create account" : "Sign in"}
              </LinkButton>
            )}
          </div>
          {server?.demo_mode && <p className="mt-4 max-w-[60ch] text-[0.93rem] text-muted">This is a public demo. Accounts and data in it can be deleted at any time, so use invented data only.</p>}
          <figure className="mt-12">
            <img src="/dashboard.webp" width={2400} height={1380} alt="A dashboard with revenue by month, revenue by region, sales channels and key figures" className="w-full rounded-xl border border-line shadow-[0_12px_40px_rgb(20_32_43/0.12)]" />
            <figcaption className="mt-3 text-[0.88rem] text-muted">A dashboard made from the included demo dataset. The shop and its orders are invented.</figcaption>
          </figure>
        </section>
        <section className="bg-canvas" aria-labelledby="how">
          <div className="mx-auto max-w-6xl px-4 py-14 sm:px-6 sm:py-20">
            <h2 id="how" className="text-3xl">From file to report</h2>
            <ol className="mt-8 grid gap-x-12 gap-y-8 sm:grid-cols-2">
              {STEPS.map(([title, text]) => (
                <li key={title} className="border-t-2 border-brand pt-4">
                  <h3 className="text-xl">{title}</h3>
                  <p className="mt-2 max-w-[52ch] text-muted">{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>
        <section className="mx-auto grid max-w-6xl gap-x-12 gap-y-8 px-4 py-14 sm:px-6 sm:py-20 lg:grid-cols-[1fr_1.4fr]" aria-labelledby="ai">
          <h2 id="ai" className="text-3xl">What the AI may and may not do</h2>
          <div className="max-w-[62ch] space-y-4 text-[1.05rem]">
            <p>The assistant works without any AI provider: a built-in analyst understands common questions about your columns.</p>
            <p>If you connect Anthropic, OpenAI or Google Gemini with your own key, the model turns a question into a plan. The plan is checked against a fixed list of operations, and the engine does the calculation. The model cannot run code or SQL.</p>
            <p>Answers keep verified results, interpretations and recommendations apart. A sentence with a number that is not in the results is removed before you see it.</p>
          </div>
        </section>
        <section className="bg-brand-dark text-white" aria-labelledby="limits">
          <div className="mx-auto max-w-6xl px-4 py-14 sm:px-6">
            <h2 id="limits" className="text-3xl">Good to know before you start</h2>
            <ul className="mt-6 grid gap-x-12 gap-y-4 text-white/90 sm:grid-cols-2">
              <li>
                Files up to {server?.max_upload_mb ?? 25} MB, {(server?.max_rows ?? 500_000).toLocaleString("en-US")} rows and {server?.max_columns ?? 200} columns.
              </li>
              <li>Forecasts come with a range and a test on past data. If your data does not suit a forecast, you get the reason instead.</li>
              <li>A correlation is reported as a correlation, never as a cause.</li>
              <li>Each workspace is separate, with four roles from viewer to owner.</li>
            </ul>
          </div>
        </section>
      </main>
      <footer className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-6 text-[0.9rem] text-muted sm:px-6">
        <span>InsightForge AI {server?.version}</span>
      </footer>
    </div>
  );
}

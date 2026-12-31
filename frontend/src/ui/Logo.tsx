export function Logo({ dark = false }: { dark?: boolean }) {
  return (
    <span className="flex items-center gap-2.5">
      <img src="/favicon.svg" alt="" width={28} height={28} />
      <span className={`text-[1.06rem] font-semibold tracking-tight whitespace-nowrap ${dark ? "text-white" : ""}`}>InsightForge AI</span>
    </span>
  );
}

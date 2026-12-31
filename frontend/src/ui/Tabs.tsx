import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";

/** Tabs with arrow keys, as the WAI-ARIA pattern describes them. */
export function Tabs({ label, tabs, value, onChange }: { label: string; tabs: { id: string; name: string; content: ReactNode }[]; value: string; onChange: (id: string) => void }) {
  const id = useId();
  const list = useRef<HTMLDivElement>(null);
  const move = (event: KeyboardEvent) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    const index = (tabs.findIndex((tab) => tab.id === value) + step + tabs.length) % tabs.length;
    onChange(tabs[index]!.id);
    list.current?.querySelectorAll<HTMLButtonElement>("[role=tab]")[index]?.focus();
  };
  return (
    <div>
      <div ref={list} role="tablist" aria-label={label} onKeyDown={move} className="mb-4 flex gap-1 overflow-x-auto border-b border-line">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`${id}-${tab.id}`}
            aria-selected={tab.id === value}
            aria-controls={`${id}-panel`}
            tabIndex={tab.id === value ? 0 : -1}
            onClick={() => onChange(tab.id)}
            className={`-mb-px min-h-10 border-b-2 px-3.5 font-medium whitespace-nowrap focus-visible:-outline-offset-2 ${tab.id === value ? "border-brand text-brand" : "border-transparent text-muted hover:text-ink"}`}
          >
            {tab.name}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${value}`}>
        {tabs.find((tab) => tab.id === value)?.content}
      </div>
    </div>
  );
}

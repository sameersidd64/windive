import { Check } from "@phosphor-icons/react";
import { Command } from "cmdk";
import { useEffect, useState } from "react";
import { desktop, type Model, save } from "./bridge";

type Filter = "all" | "open" | "free";
const FILTERS: [Filter, string][] = [
  ["all", "All"],
  ["open", "Open weights"],
  ["free", "Free"],
];
const ELSEWHERE = [
  { spec: "ollama:qwen3-vl:8b", name: "Ollama, Qwen3 VL 8B", note: "on this PC, no key" },
  { spec: "openai:gpt-6-luna", name: "GPT-6 Luna", note: "OpenAI key" },
  { spec: "anthropic:claude-haiku-5-5", name: "Claude Haiku 5.5", note: "Anthropic key" },
  { spec: "gemini:gemini-3.1-flash-lite", name: "Gemini 3.1 Flash Lite", note: "Google key" },
  { spec: "fake:demo", name: "Demo", note: "no model, no network" },
];
const price = (m: Model) => (m.free ? "free" : `$${m.in} / $${m.out}`);

export function Models({
  models,
  error,
  current,
  extras,
  onDone,
}: {
  models: Model[] | null;
  error: string;
  current: string;
  extras: { spec: string; name: string; note: string }[];
  onDone: () => void;
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  useEffect(() => {
    if (!models) desktop.send({ op: "models" });
  }, [models]);

  const pick = (provider: string) => {
    save({ provider });
    onDone();
  };
  const tick = (spec: string) => (
    <span className="w-4 shrink-0">{spec === current && <Check size={15} weight="bold" aria-label="In use" />}</span>
  );
  const row = (m: Model) => {
    const spec = `openrouter:${m.id}`;
    return (
      <Command.Item key={m.id} value={spec} keywords={[m.name, m.maker]} onSelect={() => pick(spec)}>
        {tick(spec)}
        <span className="truncate">{m.name}</span>
        <span className="shrink-0 text-[13px] text-(--soft)">{m.maker}</span>
        {m.open && <span className="shrink-0 rounded-full bg-(--fill) px-2 py-0.5 text-[12px]">Open</span>}
        <span className="ml-auto shrink-0 font-mono text-[12px] text-(--soft)">{price(m)}</span>
      </Command.Item>
    );
  };
  const other = (o: (typeof ELSEWHERE)[number]) => (
    <Command.Item key={o.spec} value={o.spec} keywords={[o.name, o.note]} onSelect={() => pick(o.spec)}>
      {tick(o.spec)}
      {o.name}
      <span className="ml-auto text-[13px] text-(--soft)">{o.note}</span>
    </Command.Item>
  );

  const shown = (models ?? []).filter((m) => filter === "all" || m[filter]);
  const picks = shown.filter((m) => m.pick);
  const rest = shown.filter((m) => !m.pick);
  const typed = query.trim();

  return (
    <Command label="Choose a model" className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-1 pb-2">
        <Command.Input
          autoFocus
          value={query}
          onValueChange={setQuery}
          placeholder={models ? `Search ${models.length} models that can see` : "Search models"}
          className="field mr-1 min-w-0 flex-1"
        />
        {FILTERS.map(([id, label]) => (
          <button key={id} type="button" className="chip shrink-0" data-on={filter === id} onClick={() => setFilter(id)}>
            {label}
          </button>
        ))}
      </div>
      <Command.List className="-mr-2 min-h-0 flex-1 overflow-y-auto pr-1">
        {!models && !error && (
          <div aria-label="Loading models" className="space-y-2 pt-2">
            {[70, 54, 62, 48, 66].map((w) => (
              <div key={w} className="h-8 animate-pulse rounded-xl bg-(--fill)" style={{ width: `${w}%` }} />
            ))}
          </div>
        )}
        {error && (
          <p className="px-3 py-2 text-(--warn)">
            {error}{" "}
            <button type="button" className="underline" onClick={() => desktop.send({ op: "models", refresh: true })}>
              Try again
            </button>
          </p>
        )}
        {models && <Command.Empty>No match. Type vendor:model to use one that is not listed.</Command.Empty>}
        {filter === "all" && extras.length > 0 && <Command.Group heading="No API key needed">{extras.map(other)}</Command.Group>}
        {picks.length > 0 && <Command.Group heading="Good first choices. Price per million tokens, in / out">{picks.map(row)}</Command.Group>}
        {rest.length > 0 && <Command.Group heading="Everything else on OpenRouter">{rest.map(row)}</Command.Group>}
        {filter === "all" && (
          <Command.Group heading="Without OpenRouter">
            {ELSEWHERE.map(other)}
          </Command.Group>
        )}
        {/^[a-z-]+:\S+$/.test(typed) && (
          <Command.Item forceMount value={`typed ${typed}`} onSelect={() => pick(typed)}>
            <span className="w-4" />
            Use {typed}
          </Command.Item>
        )}
      </Command.List>
    </Command>
  );
}

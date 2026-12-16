import { ArrowUp, CaretDown, Microphone, WaveSine, SlidersHorizontal, Stop, X } from "@phosphor-icons/react";
import { AnimatePresence, motion } from "motion/react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { desktop, type Message, type Mode, type Model, type Settings, save, type StepKind, useMessages } from "./bridge";
import { LiveSheet } from "./LiveSheet";
import { Markdown } from "./Markdown";
import { Models } from "./Models";
import { Orb, type OrbState } from "./Orb";
import { Preferences } from "./Preferences";
import { Stage } from "./Stage";

const MODES: [Mode, string, string][] = [
  ["dry-run", "Preview", "Shows where it would click and type. Touches nothing."],
  ["drive", "Do it", "Uses your mouse and keyboard. Asks before sending, deleting or paying."],
  ["guide", "Show me", "Explains and points on screen. You do the clicking."],
];
const SPRING = { type: "spring", stiffness: 420, damping: 34, mass: 0.9 } as const;
const ROUND = "press grid h-10 w-10 shrink-0 place-items-center rounded-full";
type Entry = { id: number; kind: StepKind | "answer"; text: string };
type Sheet = "log" | "models" | "settings" | "live" | null;

export function Panel() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [models, setModels] = useState<{ list: Model[] | null; error: string }>({ list: null, error: "" });
  const [open, setOpen] = useState(false);
  const [sheet, setSheet] = useState<Sheet>(null);
  const [log, setLog] = useState<Entry[]>([]);
  const [state, setState] = useState<OrbState>("idle");
  const [live, setLive] = useState(false);
  const [lost, setLost] = useState("");
  const [download, setDownload] = useState<{ part: number; note: string } | null>(null);
  const [text, setText] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const level = useRef(0);
  const count = useRef(0);

  const add = (kind: Entry["kind"], t: string) => setLog((l) => [...l.slice(-80), { id: ++count.current, kind, text: t }]);

  useMessages((m: Message) => {
    switch (m.event) {
      case "settings":
        return setSettings(m);
      case "models":
        return setModels({ list: m.error ? null : m.models, error: m.error });
      case "prepare":
        setOpen(true);
        setTimeout(() => input.current?.focus(), 80);
        return;
      case "leave":
        return setOpen(false);
      case "state":
        return setState(m.name);
      case "level":
        level.current = m.value;
        return;
      case "step":
        if (m.kind === "you" || m.kind === "error") setSheet("log");
        return add(m.kind, m.text);
      case "answer":
        setSheet("log");
        return add("answer", m.text);
      case "finished":
        return add(["error", "unverified"].includes(m.status) ? "error" : "say", m.summary || m.status);
      case "live":
        if (m.note) {
          setSheet("log");
          add("note", m.note);
        }
        return setLive(m.on);
      case "live_text":
        return m.final && m.text.trim() ? add(m.role === "user" ? "you" : "say", m.text) : undefined;
      case "download":
        return setDownload({ part: m.part, note: m.note === "ready" ? "" : m.note });
      case "engine_lost":
        return setLost(m.text);
    }
  });

  const asks = settings?.consent.length ? settings.consent : null;
  const busy = state === "working" || state === "asking";
  const mode = settings?.values.mode ?? "dry-run";
  const provider = settings?.values.provider ?? "";
  const modelName = models.list?.find((x) => `openrouter:${x.id}` === provider)?.name ?? settings?.extras.find((x) => x.spec === provider)?.name ?? provider.split(/[:/]/).pop();
  const rest: Sheet = log.length ? "log" : null;
  const flip = (s: Sheet) => setSheet((now) => (now === s ? rest : s));
  const shown = lost ? "lost" : asks && sheet !== "models" && sheet !== "settings" && sheet !== "live" ? "consent" : sheet;

  const go = () => {
    if (!text.trim() || asks) return;
    desktop.send({ op: "submit", text });
    setText("");
  };
  const goLive = () => {
    if (live) return desktop.send({ op: "live", on: false });
    if (!settings?.live.hasKey || !settings.live.agreed) return flip("live");
    setSheet(rest);
    desktop.send({ op: "live", on: true });
    desktop.window("hide");
  };
  const talk = (down: boolean) => desktop.send({ op: "mic", down });

  return (
    <Stage fps={15} open={open} calm={settings?.values.calm ?? false}>
      <AnimatePresence>
        {open && (
          <motion.main
            key="panel"
            className="fixed inset-x-5 bottom-5 flex items-end gap-3"
            initial={{ opacity: 0, y: 46, scale: 0.9 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 26, scale: 0.95, transition: { duration: 0.16 } }}
            transition={SPRING}
            onKeyDown={(e) => {
              if (e.key !== "Escape") return;
              if (sheet === "models" || sheet === "settings" || sheet === "live") setSheet(rest);
              else desktop.window("hide");
            }}
          >
            <div className="flex min-w-0 flex-1 flex-col gap-2.5">
              <AnimatePresence>
                {shown && (
                  <motion.section
                    key="sheet"
                    data-glass="28"
                    className="flex max-h-[440px] flex-col rounded-[28px] p-5"
                    initial={{ opacity: 0, y: 70, scaleY: 0.5, scaleX: 0.94 }}
                    animate={{ opacity: 1, y: 0, scaleY: 1, scaleX: 1 }}
                    exit={{ opacity: 0, y: 50, scaleY: 0.6, transition: { duration: 0.15 } }}
                    style={{ originY: 1 }}
                    transition={SPRING}
                  >
                    {shown === "lost" && (
                      <div className="space-y-3">
                        <p>{lost}</p>
                        <button type="button" className="plain" onClick={() => desktop.window("quit")}>
                          Quit WinDive
                        </button>
                      </div>
                    )}
                    {shown === "consent" && asks && <Consent asks={asks} onModels={() => setSheet("models")} />}
                    {shown === "models" && (
                      <Models models={models.list} error={models.error} current={provider} extras={settings?.extras ?? []} onDone={() => setSheet(rest)} />
                    )}
                    {shown === "settings" && settings && <Preferences s={settings} download={download} />}
                    {shown === "live" && settings && <LiveSheet s={settings} onStart={goLive} />}
                    {shown === "log" && <Log log={log} />}
                  </motion.section>
                )}
              </AnimatePresence>

              <section data-glass="28" className="rounded-[28px] p-3">
                <div className="flex items-center gap-3 pl-1">
                  <Orb state={state} size={34} level={level} />
                  <input
                    ref={input}
                    aria-label="What should I do?"
                    className="h-11 min-w-0 flex-1 bg-transparent text-[17px] placeholder:text-(--soft) disabled:opacity-60"
                    placeholder={asks ? "Read the note above to start" : live ? "Live. Just talk, or type" : busy ? "Working. Type to change course" : "What should I do?"}
                    value={text}
                    disabled={!!asks}
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && !e.nativeEvent.isComposing && go()}
                  />
                  {!text && !busy && (
                    <button
                      type="button"
                      aria-label={live ? "End Live" : "Start Live"}
                      aria-pressed={live}
                      title={live ? "End Live" : "Live: an open conversation"}
                      className={`${ROUND} ${live ? "bg-sea text-ink" : "bg-(--fill) hover:bg-(--fill-strong)"}`}
                      onClick={goLive}
                    >
                      <WaveSine size={20} />
                    </button>
                  )}
                  {text ? (
                    <button type="button" aria-label="Go" className={`${ROUND} bg-silver text-ink`} onClick={go}>
                      <ArrowUp size={18} weight="bold" />
                    </button>
                  ) : busy ? (
                    <button
                      type="button"
                      aria-label="Stop"
                      className={`${ROUND} bg-silver text-ink`}
                      onClick={() => desktop.send({ op: "stop" })}
                    >
                      <Stop size={16} weight="fill" />
                    </button>
                  ) : (
                    <button
                      type="button"
                      aria-label="Hold to talk"
                      title="Hold to talk"
                      disabled={!!asks || live}
                      className={`${ROUND} disabled:opacity-50 ${state === "listening" ? "bg-sea text-ink" : "bg-(--fill) hover:bg-(--fill-strong)"}`}
                      onPointerDown={(e) => {
                        e.currentTarget.setPointerCapture(e.pointerId);
                        talk(true);
                      }}
                      onPointerUp={() => talk(false)}
                      onPointerCancel={() => talk(false)}
                    >
                      <Microphone size={18} />
                    </button>
                  )}
                </div>
                <div className="mt-2 flex items-center gap-1">
                  <div role="radiogroup" aria-label="Mode" className="flex shrink-0 rounded-full bg-(--fill) p-0.5">
                    {MODES.map(([id, label, tip]) => (
                      <button
                        key={id}
                        type="button"
                        role="radio"
                        aria-checked={mode === id}
                        title={tip}
                        className={`press relative h-7 rounded-full px-3 text-[13px] ${mode === id ? "" : "text-(--soft)"}`}
                        onClick={() => save({ mode: id })}
                      >
                        {mode === id && (
                          <motion.span layoutId="mode" transition={SPRING} className="absolute inset-0 rounded-full bg-(--fill-strong)" />
                        )}
                        <span className="relative">{label}</span>
                      </button>
                    ))}
                  </div>
                  <span className="ml-2 truncate text-[13px] text-(--soft)">
                    {settings && `Hold ${settings.values.hotkey} to talk`}
                  </span>
                  <button
                    type="button"
                    aria-label={`Model: ${modelName}`}
                    className="chip ml-auto min-w-0 shrink-0"
                    data-on={sheet === "models"}
                    onClick={() => flip("models")}
                  >
                    <span className="max-w-44 truncate">{modelName}</span>
                    <CaretDown size={12} weight="bold" className="shrink-0" />
                  </button>
                </div>
              </section>
            </div>

            <nav className="flex flex-col gap-2.5 pb-[3px]">
              <Round label="Hide" onClick={() => desktop.window("hide")}>
                <X size={17} />
              </Round>
              <Round label="Settings" on={sheet === "settings"} onClick={() => flip("settings")}>
                <SlidersHorizontal size={19} />
              </Round>
            </nav>
          </motion.main>
        )}
      </AnimatePresence>
    </Stage>
  );
}

function Round({ label, on, onClick, children }: { label: string; on?: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <motion.button
      type="button"
      data-glass="24"
      aria-label={label}
      aria-pressed={on}
      title={label}
      whileTap={{ scale: 1.12 }}
      transition={{ type: "spring", stiffness: 600, damping: 16 }}
      className={`grid h-12 w-12 place-items-center rounded-full ${on ? "" : "text-(--soft) hover:text-[rgb(var(--ink))]"}`}
      onClick={onClick}
    >
      {children}
    </motion.button>
  );
}

function Consent({ asks, onModels }: { asks: Settings["consent"]; onModels: () => void }) {
  return (
    <div className="space-y-3">
      <h1 className="text-[19px] font-medium tracking-tight">What leaves this PC while a request runs</h1>
      <dl className="space-y-2">
        {asks.map((a) => (
          <div key={a.who}>
            <dt className="font-medium">{a.who}</dt>
            <dd className="text-(--soft)">{a.gets.join(", ")}</dd>
          </div>
        ))}
      </dl>
      <p className="text-(--soft)">
        Close anything private first. Between requests nothing is sent. WinDive has no server and no tracking.
      </p>
      <div className="flex gap-2 pt-1">
        <button type="button" className="primary" onClick={() => desktop.send({ op: "agree" })}>
          Agree and start
        </button>
        <button type="button" className="plain" onClick={onModels}>
          Choose another model
        </button>
      </div>
    </div>
  );
}

const LINE: Record<StepKind, string> = {
  you: "pt-2 text-[16px] font-medium",
  cmd: "truncate font-mono text-[12.5px] text-(--soft)",
  note: "text-(--soft)",
  error: "text-(--warn)",
  say: "",
};

function Log({ log }: { log: Entry[] }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => end.current?.scrollIntoView({ block: "end" }), [log.length]);
  return (
    <div role="log" className="min-h-0 flex-1 space-y-1.5 overflow-y-auto select-text">
      {log.map((e) => (
        <motion.div key={e.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={SPRING}>
          {e.kind === "answer" ? <Markdown text={e.text} /> : <p className={LINE[e.kind]}>{e.text}</p>}
        </motion.div>
      ))}
      <div ref={end} />
    </div>
  );
}

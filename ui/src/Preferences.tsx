import { type ReactNode, useState } from "react";
import { desktop, type Settings, save, type Values } from "./bridge";

function Row({ label, note, children }: { label: string; note?: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[1fr_15rem] items-center gap-5 border-t border-(--rule) py-2.5 first:border-0 first:pt-0">
      <div>
        <div>{label}</div>
        {note && <div className="text-[13px] leading-snug text-(--soft)">{note}</div>}
      </div>
      <div className="flex justify-end">{children}</div>
    </div>
  );
}

function Switch({ label, on, set }: { label: string; on: boolean; set: (on: boolean) => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      onClick={() => set(!on)}
      className={`press relative h-7 w-12 rounded-full ${on ? "bg-sea" : "bg-(--fill-strong)"}`}
    >
      <span
        className={`absolute top-1 left-1 h-5 w-5 rounded-full transition-transform duration-200 ${on ? "translate-x-5 bg-ink" : "bg-white/90"}`}
      />
    </button>
  );
}

export function Preferences({ s, download }: { s: Settings; download: { part: number; note: string } | null }) {
  const v = s.values;
  const [key, setKey] = useState("");

  const toggle = (name: keyof Values, label: string, note: string) => (
    <Row label={label} note={note}>
      <Switch label={label} on={v[name] === true} set={(on) => save({ [name]: on })} />
    </Row>
  );
  const choose = (name: "hotkey" | "stt" | "clap", label: string, options: [string | number, string][]) => (
    <select
      aria-label={label}
      className="field"
      value={v[name]}
      onChange={(e) => save({ [name]: name === "clap" ? Number(e.target.value) : e.target.value })}
    >
      {options.some(([o]) => o === v[name]) || <option value={v[name]}>{v[name]}</option>}
      {options.map(([o, text]) => (
        <option key={o} value={o}>
          {text}
        </option>
      ))}
    </select>
  );

  return (
    <div className="-mr-2 min-h-0 flex-1 overflow-y-auto pr-3">
      <label className="block pb-3">
        <span>Always remember</span>
        <span className="block text-[13px] leading-snug text-(--soft)">
          One wish per line, sent with every request. Or just say “remember…” or “always…”
        </span>
        <textarea
          key={v.remember}
          className="field mt-2 h-20 resize-none py-2 leading-snug"
          maxLength={2000}
          placeholder={"Always open links in Chrome\nMy shop is called Parallax"}
          defaultValue={v.remember}
          onBlur={(e) => e.target.value !== v.remember && save({ remember: e.target.value.trim() })}
        />
      </label>
      {s.needsKey && (
        <Row label={`Key for ${s.vendor}`} note={s.keySource}>
          <form
            className="flex w-full gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              desktop.send({ op: "key", key });
              setKey("");
            }}
          >
            <input
              type="password"
              aria-label={`API key for ${s.vendor}`}
              className="field min-w-0"
              placeholder="Paste a key"
              value={key}
              onChange={(e) => setKey(e.target.value)}
            />
            <button type="submit" className="plain shrink-0 !px-3 !py-1">
              {key ? "Save" : "Forget"}
            </button>
          </form>
        </Row>
      )}
      <Row label="Talk key" note="Hold it to talk, tap it to type">
        {choose("hotkey", "Talk key", s.hotkeys.map((h) => [h, h]))}
      </Row>
      <Row label="Speech to text" note={`Now using ${s.sttUsed}`}>
        {choose("stt", "Speech to text", [
          ["auto", "Automatic"],
          ["whisper:small", "On this PC (Whisper)"],
          ["openrouter:google/gemini-3.1-flash-lite", "OpenRouter"],
          ["openai:gpt-4o-mini-transcribe", "OpenAI"],
        ])}
      </Row>
      {!s.speechReady && (
        <Row label="Keep my voice on this PC" note={download?.note || `Downloads Whisper from huggingface.co, ${s.speechMB} MB`}>
          {download && !download.note ? (
            <div
              role="progressbar"
              aria-valuenow={Math.round(download.part * 100)}
              className="h-1.5 w-full overflow-hidden rounded-full bg-(--fill)"
            >
              <div className="h-full origin-left bg-sea" style={{ transform: `scaleX(${download.part})` }} />
            </div>
          ) : (
            <button type="button" className="plain" onClick={() => desktop.send({ op: "speech" })}>
              Download
            </button>
          )}
        </Row>
      )}
      <Row label="Language" note="Leave empty to detect it">
        <input
          aria-label="Language code"
          className="field"
          placeholder="en, de, ar, hi"
          defaultValue={v.language}
          onBlur={(e) => save({ language: e.target.value.trim() })}
        />
      </Row>
      {toggle("speak", "Read replies aloud", "With Windows' own voice, offline")}
      {toggle("second_check", "Double-check with the model", "Asks it whether a step is risky and whether the task is done")}
      <Row label="Clap to wake or hide" note="Keeps the microphone open. The sound stays in memory on this PC">
        {choose("clap", "Clap to wake or hide", [
          [0, "Off"],
          [1, "One clap"],
          [2, "Two claps"],
        ])}
      </Row>
      {toggle("dive", "Dive in on wake", "The splash across your desktop")}
      {toggle("recordable", "Show WinDive in recordings", "Turn on to film it. Otherwise screen recorders cannot see it")}
      {toggle("calm", "Calmer glass", "Solid panels, easier on the eyes and the battery")}
    </div>
  );
}

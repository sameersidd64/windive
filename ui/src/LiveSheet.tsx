import { useState } from "react";
import { desktop, type Settings, save } from "./bridge";

const KEYS: Record<string, string> = { gemini: "aistudio.google.com/apikey", openai: "platform.openai.com/api-keys" };

/** Live listens and watches the whole time, so it has its own key, its own
 *  explanation and its own yes. */
export function LiveSheet({ s, onStart }: { s: Settings; onStart: () => void }) {
  const { live } = s;
  const [key, setKey] = useState("");
  const ready = live.hasKey && live.agreed;
  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-[19px] font-medium tracking-tight">Live: talk, and it acts while you speak</h1>
        <p className="text-(--soft)">
          While Live is on, {live.who} gets your microphone and your whole display the entire time, also when you are
          silent. It ends when you press End or Esc twice, or after five quiet minutes.
        </p>
      </header>
      <div className="grid grid-cols-2 gap-3">
        <label className="space-y-1.5">
          <span>Model</span>
          <select className="field" value={s.values.live} onChange={(e) => save({ live: e.target.value })}>
            {live.models.map((m) => (
              <option key={m.spec} value={m.spec}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <form
          className="space-y-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            if (key) desktop.send({ op: "key", key, live: true });
            setKey("");
          }}
        >
          <label htmlFor="live-key">{live.hasKey ? "Key saved. Paste to replace" : `Key from ${KEYS[live.vendor]}`}</label>
          <span className="flex gap-2">
            <input
              id="live-key"
              type="password"
              className="field min-w-0"
              placeholder={live.hasKey ? live.keySource : "Paste a key"}
              value={key}
              onChange={(e) => setKey(e.target.value)}
            />
            <button type="submit" disabled={!key} className="plain shrink-0 !px-3 !py-1 disabled:opacity-50">
              Save
            </button>
          </span>
        </form>
      </div>
      <button
        type="button"
        disabled={!live.hasKey}
        className="primary disabled:opacity-50"
        onClick={() => (ready ? onStart() : desktop.send({ op: "agree_live" }))}
      >
        {ready ? "Start Live" : live.hasKey ? "Agree" : "Add a key first"}
      </button>
    </div>
  );
}

import { AnimatePresence, motion } from "motion/react";
import { useRef, useState } from "react";
import { desktop, useMessages } from "./bridge";
import { Orb, type OrbState } from "./Orb";
import { Stage } from "./Stage";

const SPRING = { type: "spring", stiffness: 420, damping: 32 } as const;

/** What WinDive is doing while the panel is away. It never takes the keyboard,
 *  so answering a question leaves your app in front. */
export function Island() {
  const [open, setOpen] = useState(false);
  const [calm, setCalm] = useState(false);
  const [state, setState] = useState<OrbState>("idle");
  const [line, setLine] = useState("");
  const [ask, setAsk] = useState<{ what: string; why: string } | null>(null);
  const level = useRef(0);
  const timer = useRef(0);

  const stay = () => clearTimeout(timer.current);
  const leave = (ms: number) => {
    stay();
    timer.current = window.setTimeout(() => {
      setOpen(false);
      timer.current = window.setTimeout(() => desktop.window("hide"), 220);
    }, ms);
  };

  useMessages((m) => {
    switch (m.event) {
      case "settings":
        return setCalm(m.values.calm);
      case "prepare":
        setOpen(true);
        return state === "idle" ? leave(6000) : stay();
      case "level":
        level.current = m.value;
        return;
      case "state":
        setState(m.name);
        if (m.name === "idle") return leave(1200);
        stay();
        setOpen(true);
        return setLine(m.detail);
      case "live":
        if (m.note) setLine(m.note);
        return m.on ? stay() : leave(m.note ? 6000 : 1200);
      case "live_text":
        return m.text.trim() ? setLine(m.text.trim().slice(-90)) : undefined;
      case "confirm":
        return setAsk(m);
      case "confirm_closed":
        return setAsk(null);
      case "step":
        if (m.kind === "cmd" || m.kind === "you") return;
        setLine(m.text);
        if (state === "idle") leave(5000);
        return;
      case "finished":
        setLine(m.summary || m.status);
        return leave(m.status === "done" ? 4500 : 8000);
    }
  });

  return (
    <Stage fps={8} open={open} calm={calm}>
      <AnimatePresence>
        {open && (
          <motion.div
            key="island"
            className="fixed inset-x-6 bottom-6 flex flex-col items-center gap-2.5"
            initial={{ opacity: 0, y: 40, scale: 0.7 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 24, scale: 0.85, transition: { duration: 0.16 } }}
            transition={SPRING}
          >
            <AnimatePresence>
              {ask && (
                <motion.section
                  key="ask"
                  role="alertdialog"
                  aria-label="WinDive needs your OK"
                  data-glass="26"
                  className="w-full rounded-[26px] p-4"
                  initial={{ opacity: 0, y: 46, scale: 0.8 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 30, transition: { duration: 0.14 } }}
                  transition={SPRING}
                >
                  <p className="text-[13px] text-(--soft)">May I do this?</p>
                  <p className="line-clamp-2 text-[16px] font-medium break-words">{ask.what}</p>
                  <p className="line-clamp-1 text-[13px] text-(--soft)">{ask.why}</p>
                  <div className="mt-3 flex justify-end gap-2">
                    <button type="button" className="plain" onClick={() => desktop.send({ op: "reply", yes: false })}>
                      Don't do it
                    </button>
                    <button type="button" className="primary" onClick={() => desktop.send({ op: "reply", yes: true })}>
                      Allow once
                    </button>
                  </div>
                </motion.section>
              )}
            </AnimatePresence>
            <div data-glass="25" className="flex h-[50px] max-w-full items-center gap-3 rounded-full pr-5 pl-2">
              <Orb state={state} size={34} level={level} />
              <motion.span
                key={line}
                role="status"
                className="truncate text-[15px]"
                initial={{ opacity: 0, y: 9 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.18 }}
              >
                {line}
              </motion.span>
              {["working", "asking", "live"].includes(state) && (
                <button
                  type="button"
                  title="Or press Esc twice"
                  className="chip -mr-3 shrink-0"
                  onClick={() => desktop.send({ op: "stop" })}
                >
                  {state === "live" ? "End" : "Stop"}
                </button>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </Stage>
  );
}

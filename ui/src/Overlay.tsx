import { AnimatePresence, motion } from "motion/react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Backdrop } from "./backdrop";
import { type Args, type Message, useMessages } from "./bridge";
import { splash } from "./splash";

type Show = Extract<Message, { event: "show" }>;
type Pt = { x: number; y: number };
type Mark = { key: number; id: string; verb: string; a: Args; size: [number, number]; until: number };
type Arrow = Pt & { label: string; press: number; until: number };

const COLOURS: Record<string, string> = {
  red: "#ff5a52", orange: "#ff9f45", yellow: "#ffd84d", green: "#4cd07d", mint: "#6fe3c1", teal: "#3cc3c9",
  cyan: "#58d5f5", blue: "#5aa2ff", indigo: "#7c7bff", purple: "#b57bff", pink: "#ff7ab8", brown: "#b98a62",
  gray: "#a5afba", white: "#ffffff", black: "#111111",
};
const n = (v: Args[string]) => Number(v ?? 0);

/** The see-through layer over the whole display: the arrow that shows where
 *  WinDive acts, its drawings, and the dive-in. Clicks pass straight through. */
export function Overlay() {
  const [marks, setMarks] = useState<Mark[]>([]);
  const [arrow, setArrow] = useState<Arrow | null>(null);
  const [guide, setGuide] = useState(false);
  const water = useRef<HTMLCanvasElement>(null);
  const count = useRef(0);

  const clear = () => {
    setMarks([]);
    setArrow(null);
  };

  useMessages((m) => {
    if (m.event === "settings") setGuide(m.values.mode === "guide");
    else if (m.event === "clear" || (m.event === "step" && m.kind === "you")) clear();
    else if (m.event === "dive") void dive(m);
    else if (m.event === "show") show(m);
  });

  async function dive(at: Pt) {
    const still = new Backdrop(5);
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) await still.start(true);
    if (still.ready && water.current) splash(water.current, still.video, at);
  }

  function show({ verb, args: a, size }: Show) {
    const now = Date.now();
    const kind = verb.replace(/^el_/, "");
    const at = (x: number, y: number) => ({ x: (x * innerWidth) / size[0], y: (y * innerHeight) / size[1] });
    const centre = () => at(n(a.x) + n(a.w) / 2, n(a.y) + n(a.h) / 2);
    if (kind === "clear") return setMarks([]);
    if (kind === "erase") return setMarks((all) => (a.id ? all.filter((x) => x.id !== a.id) : []));
    if (["point_at", "point"].includes(kind)) {
      return setArrow({ ...centre(), label: String(a.label ?? ""), press: 0, until: now + 25_000 });
    }
    if (["press", "type", "focus", "click", "double", "move", "scroll"].includes(kind)) {
      const press = ["press", "click", "double"].includes(kind) && "x" in a ? now : 0;
      return "x" in a ? setArrow({ ...centre(), label: "", press, until: now + 4000 }) : undefined;
    }
    if (kind === "drag") return setArrow({ ...at(n(a.x2), n(a.y2)), label: "", press: 0, until: now + 4000 });
    if (["box", "highlight", "circle", "ellipse", "line", "arrow", "stroke", "step", "label", "card", "text", "pen", "marker"].includes(kind)) {
      const id = String(a.id ?? "");
      const until = a.keep ? Number.POSITIVE_INFINITY : now + (guide ? 25_000 : 3500);
      setMarks((all) => [...all.filter((x) => !id || x.id !== id).slice(-39), { key: ++count.current, id, verb: kind, a, size, until }]);
    }
  }

  useEffect(() => {
    const ends = [...marks.map((m) => m.until), arrow?.until ?? Number.POSITIVE_INFINITY];
    const next = Math.min(...ends) - Date.now();
    if (!Number.isFinite(next)) return;
    const t = setTimeout(() => {
      const now = Date.now();
      setMarks((all) => all.filter((m) => m.until > now));
      setArrow((x) => (x && x.until > now ? x : null));
    }, Math.max(0, next) + 5);
    return () => clearTimeout(t);
  }, [marks, arrow]);

  return (
    <>
      <canvas ref={water} aria-hidden className="pointer-events-none fixed inset-0 h-full w-full" />
      <AnimatePresence>
        {marks.map((m) => (
          <motion.div key={m.key} className="fixed inset-0" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <Drawing m={m} />
          </motion.div>
        ))}
      </AnimatePresence>
      <AnimatePresence>
        {arrow && (
          <motion.div
            key="arrow"
            className="fixed top-0 left-0"
            initial={{ x: arrow.x + 110, y: arrow.y + 90, opacity: 0 }}
            animate={{ x: arrow.x, y: arrow.y, opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ type: "spring", stiffness: 260, damping: 26, mass: 0.7, opacity: { duration: 0.15 } }}
          >
            {arrow.press > 0 && (
              <motion.span
                key={arrow.press}
                className="absolute -top-8 -left-8 h-16 w-16 rounded-full border-[3px] border-sea shadow-[0_0_0_1.5px_#12171a99,inset_0_0_0_1.5px_#12171a99]"
                initial={{ scale: 0.1, opacity: 0 }}
                animate={{ scale: [0.1, 1], opacity: [0, 1, 0] }}
                transition={{ delay: 0.2, duration: 0.5, ease: "easeOut" }}
              />
            )}
            <svg aria-hidden width="30" height="34" viewBox="-2 -2 30 34" className="absolute -top-0.5 -left-0.5 drop-shadow-md">
              <path d="M0 0 9 28.5 13.6 17.2 25 12.6Z" fill="var(--color-ink)" stroke="white" strokeWidth="2.6" strokeLinejoin="round" />
            </svg>
            {arrow.label && <Tag at={{ x: 24, y: 26 }}>{arrow.label}</Tag>}
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}

function Tag({ at, children }: { at: Pt; children: ReactNode }) {
  return (
    <span
      className="absolute w-max max-w-72 rounded-xl bg-[#12171aeb] px-3 py-1.5 text-[14px] leading-snug font-medium whitespace-pre-wrap text-white shadow-lg ring-1 ring-white/20"
      style={{ left: Math.min(at.x, innerWidth - 300), top: Math.min(at.y, innerHeight - 60) }}
    >
      {children}
    </span>
  );
}

function Drawing({ m }: { m: Mark }) {
  const { a, verb } = m;
  const kx = innerWidth / m.size[0];
  const ky = innerHeight / m.size[1];
  const at = (x: number, y: number): Pt => ({ x: x * kx, y: y * ky });
  const named = String(a.color ?? "");
  const colour = named.startsWith("#") ? named : (COLOURS[named] ?? "#86e0d3");
  const box = "w" in a ? { x: n(a.x) * kx, y: n(a.y) * ky, w: n(a.w) * kx, h: n(a.h) * ky } : null;
  const text = String(a.text ?? a.label ?? "");
  const marker = verb === "marker";
  const width = n(a.width) || (marker ? 16 : 3);
  let path = "";
  let tag: Pt | null = null;

  if ((verb === "box" || verb === "highlight") && box) {
    path = `M${box.x - 5} ${box.y - 5}h${box.w + 10}v${box.h + 10}h${-box.w - 10}Z`;
    tag = { x: box.x - 5, y: box.y + box.h + 14 };
  } else if (verb === "circle" || verb === "ellipse") {
    const c = box ? { x: box.x + box.w / 2, y: box.y + box.h / 2 } : at(n(a.x), n(a.y));
    const rx = box ? box.w / 2 + 6 : n(a.r) * kx;
    const ry = box ? box.h / 2 + 6 : n(a.r) * ky;
    path = `M${c.x - rx} ${c.y}a${rx} ${ry} 0 1 0 ${rx * 2} 0a${rx} ${ry} 0 1 0 ${-rx * 2} 0`;
    tag = { x: c.x - rx, y: c.y + ry + 10 };
  } else if (verb === "line" || verb === "arrow") {
    const to = "x2" in a ? at(n(a.x2), n(a.y2)) : box ? { x: box.x + box.w / 2, y: box.y + box.h / 2 } : at(n(a.x), n(a.y));
    const from = "x1" in a ? at(n(a.x1), n(a.y1)) : { x: to.x + (to.x > 150 ? -120 : 120), y: to.y + (to.y > 120 ? -85 : 85) };
    const bow = verb === "line" || a.straight ? 0 : 0.14;
    const mid = { x: (from.x + to.x) / 2 + (to.y - from.y) * bow, y: (from.y + to.y) / 2 + (from.x - to.x) * bow };
    path = `M${from.x} ${from.y}Q${mid.x} ${mid.y} ${to.x} ${to.y}`;
    if (verb === "arrow") {
      const angle = Math.atan2(to.y - mid.y, to.x - mid.x);
      for (const s of [-0.5, 0.5]) path += `M${to.x} ${to.y}l${-17 * Math.cos(angle + s)} ${-17 * Math.sin(angle + s)}`;
    }
    tag = { x: from.x + 6, y: from.y + 6 };
  } else if (verb === "stroke" || verb === "pen" || marker) {
    let points = (a.pts as number[][] | undefined) ?? [];
    if (a.moves) {
      let [x, y] = [n(a.x), n(a.y)];
      points = [[x, y], ...(a.moves as number[][]).map(([dx, dy]) => [(x += dx), (y += dy)])];
    }
    path = points.map(([x, y], i) => `${i ? "L" : "M"}${x * kx} ${y * ky}`).join("");
  } else tag = box ? { x: box.x, y: box.y + box.h + 8 } : at(n(a.x), n(a.y));

  return (
    <>
      {path && (
        <svg aria-hidden className="absolute inset-0 h-full w-full" fill="none" strokeLinecap="round" strokeLinejoin="round">
          {!marker && <path d={path} stroke="#12171acc" strokeWidth={width + 3.5} />}
          <motion.path
            d={path}
            stroke={colour}
            strokeOpacity={marker ? 0.45 : 1}
            strokeWidth={width}
            initial={{ pathLength: 0 }}
            animate={{ pathLength: 1 }}
            transition={{ duration: 0.4, ease: "easeOut" }}
          />
        </svg>
      )}
      {verb === "step" && tag && (
        <>
          <span
            className="absolute -mt-4 -ml-4 grid h-8 w-8 place-items-center rounded-full bg-ink text-[15px] font-semibold text-white ring-2 ring-sea"
            style={{ left: box?.x ?? tag.x, top: box?.y ?? tag.y }}
          >
            {n(a.n)}
          </span>
          {text && <Tag at={{ x: (box?.x ?? tag.x) + 22, y: (box?.y ?? tag.y) - 16 }}>{text}</Tag>}
        </>
      )}
      {verb !== "step" && text && tag && <Tag at={tag}>{text}</Tag>}
    </>
  );
}

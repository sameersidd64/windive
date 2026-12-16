import { memo, useEffect, useRef } from "react";

export type OrbState = "idle" | "listening" | "hearing" | "working" | "asking" | "live";

/** A smoked glass ball, half full of lit water. The waterline is the state light:
 *  it moves with your voice, rolls while thinking, and lies flat at rest. */
export const Orb = memo(function Orb({ state, size, level }: { state: OrbState; size: number; level: { current: number } }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const swing = useRef(0);
  const tilt = useRef(0);
  const glow = useRef(0.6);
  useEffect(() => {
    const c = ref.current!;
    const k = devicePixelRatio;
    c.width = c.height = size * k;
    const g = c.getContext("2d")!;
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const r = size / 2;
    let loop = 0;
    let t = 0;

    const line = (phase: number, height: number) => {
      g.beginPath();
      for (let i = 0; i <= 24; i++) {
        const x = i / 12 - 1;
        const y = Math.sin(x * 3.6 + t * 5 + phase) * Math.cos(x * 1.35) * swing.current * height;
        g.lineTo(x * r * 1.1, (y + 0.06) * r);
      }
    };
    const fill = (stops: [number, string][], y0: number, y1: number) => {
      const s = g.createLinearGradient(0, y0 * r, 0, y1 * r);
      for (const [at, colour] of stops) s.addColorStop(at, colour);
      g.fillStyle = s;
    };

    const draw = () => {
      t += 1 / 60;
      const voice = state === "listening" || state === "live" ? 0.1 + level.current * 0.55 : 0;
      const busy = (state === "working" || state === "hearing") && !calm;
      const want = busy ? 0.24 : voice;
      const roll = busy ? Math.sin(t * 2.3) * 0.5 : 0;
      const light = state === "idle" ? 0.6 : 1;
      swing.current += (want - swing.current) * 0.14;
      tilt.current += (roll - tilt.current) * 0.12;
      glow.current += (light - glow.current) * 0.1;

      g.setTransform(k, 0, 0, k, r * k, r * k);
      g.clearRect(-r, -r, size, size);
      g.save();
      g.beginPath();
      g.arc(0, 0, r - 0.75, 0, 7);
      g.clip();
      fill([[0, "#3b4448"], [0.35, "#14191c"], [1, "#0a0e10"]], -1, 0.4);
      g.fillRect(-r, -r, size, size);

      g.save();
      g.rotate(tilt.current);
      g.globalAlpha = glow.current;
      // The far wave, then the near one, with light gathered at the surface.
      line(1.9, 1.25);
      g.lineTo(r * 1.2, r * 1.5);
      g.lineTo(-r * 1.2, r * 1.5);
      g.closePath();
      fill([[0, "rgba(134,224,211,.75)"], [1, "rgba(34,92,94,.2)"]], 0, 1);
      g.fill();
      line(0, 1);
      g.lineTo(r * 1.2, r * 1.5);
      g.lineTo(-r * 1.2, r * 1.5);
      g.closePath();
      fill([[0, "#e9fffa"], [0.16, "#9ce9dc"], [0.55, "#3f9a94"], [1, "#16474b"]], -0.05, 1);
      g.fill();
      line(0, 1);
      g.strokeStyle = "rgba(255,255,255,.95)";
      g.lineWidth = Math.max(1, size / 30);
      g.stroke();
      g.restore();

      const top = g.createRadialGradient(0, -r * 1.02, 0, 0, -r * 0.86, r * 0.75);
      top.addColorStop(0, "rgba(255,255,255,.6)");
      top.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = top;
      g.fillRect(-r, -r, size, size);
      g.restore();
      g.beginPath();
      g.arc(0, 0, r - 0.75, 0, 7);
      g.strokeStyle = "rgba(255,255,255,.32)";
      g.lineWidth = 1;
      g.stroke();

      const still = !busy && voice === 0 && swing.current < 0.003 && Math.abs(tilt.current) < 0.003 && Math.abs(light - glow.current) < 0.01;
      if (!still) loop = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(loop);
  }, [state, size, level]);
  return <canvas ref={ref} aria-hidden style={{ width: size, height: size }} className="shrink-0 rounded-full" />;
});

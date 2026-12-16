import { type ReactNode, useEffect, useRef } from "react";
import { Backdrop } from "./backdrop";
import { desktop, useMessages } from "./bridge";
import { Glass } from "./glass";

/** The glass under a window's page, and the mouse: clicks land on glass and pass through everywhere else. */
export function Stage({ fps, open, calm, children }: { fps: number; open: boolean; calm: boolean; children: ReactNode }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const parts = useRef<{ backdrop: Backdrop; glass: Glass } | null>(null);

  useEffect(() => {
    const backdrop = new Backdrop(fps);
    const glass = new Glass(canvas.current!, backdrop);
    parts.current = { backdrop, glass };
    let told = "";
    const tell = setInterval(() => {
      const rects = [...document.querySelectorAll("[data-glass]")].map((el) => {
        const r = el.getBoundingClientRect();
        return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
      });
      const now = JSON.stringify(rects);
      if (now !== told) desktop.window("glass", rects);
      told = now;
    }, 60);
    return () => {
      clearInterval(tell);
      glass.dispose();
      backdrop.stop();
    };
  }, [fps]);

  useEffect(() => {
    const quiet = matchMedia("(prefers-reduced-transparency: reduce), (prefers-contrast: more)");
    const apply = () => {
      parts.current!.glass.solid = calm || quiet.matches;
    };
    apply();
    quiet.addEventListener("change", apply);
    return () => quiet.removeEventListener("change", apply);
  }, [calm]);

  useMessages((m) => {
    if (m.event !== "prepare") return;
    const { backdrop, glass } = parts.current!;
    void backdrop.start().then(() => {
      glass.start();
      desktop.window("show", m.focus);
    });
  });

  useEffect(() => {
    if (open) return;
    const t = setTimeout(() => {
      parts.current?.glass.stop();
      parts.current?.backdrop.stop();
    }, 260);
    return () => clearTimeout(t);
  }, [open]);

  return (
    <>
      <canvas ref={canvas} aria-hidden className="pointer-events-none fixed inset-0 h-full w-full" />
      {children}
    </>
  );
}

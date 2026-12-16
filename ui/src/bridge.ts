import { useEffect, useRef } from "react";

export type Mode = "dry-run" | "drive" | "guide";
export type Values = {
  provider: string;
  second_check: boolean;
  stt: string;
  language: string;
  speak: boolean;
  hotkey: string;
  mode: Mode;
  clap: number;
  dive: boolean;
  recordable: boolean;
  calm: boolean;
  live: string;
  remember: string;
};
export type Settings = {
  event: "settings";
  version: string;
  values: Values;
  hotkeys: string[];
  extras: { spec: string; name: string; note: string }[];
  vendor: string;
  needsKey: boolean;
  hasKey: boolean;
  keySource: string;
  sttUsed: string;
  speechReady: boolean;
  speechMB: number;
  live: {
    models: { spec: string; name: string }[];
    vendor: string;
    who: string;
    hasKey: boolean;
    keySource: string;
    agreed: boolean;
  };
  consent: { who: string; gets: string[] }[];
};
export type Model = {
  id: string;
  name: string;
  maker: string;
  in: number;
  out: number;
  open: boolean;
  free: boolean;
  pick: boolean;
};
export type StepKind = "you" | "cmd" | "say" | "note" | "error";
export type Args = Record<string, number | string | boolean | number[][] | undefined>;
export type Message =
  | Settings
  | { event: "models"; models: Model[]; error: string }
  | { event: "state"; name: "idle" | "listening" | "hearing" | "working" | "asking" | "live"; detail: string }
  | { event: "step"; kind: StepKind; text: string }
  | { event: "show"; verb: string; args: Args; size: [number, number] }
  | { event: "confirm"; what: string; why: string }
  | { event: "answer"; text: string }
  | { event: "live"; on: boolean; note: string }
  | { event: "live_text"; role: "user" | "agent"; text: string; final: boolean }
  | { event: "finished"; status: string; summary: string }
  | { event: "level"; value: number }
  | { event: "download"; part: number; note: string }
  | { event: "engine_lost"; text: string }
  | { event: "dive"; x: number; y: number }
  | { event: "prepare"; focus?: boolean }
  | { event: "confirm_closed" | "ready" | "leave" | "clear" };

type Bridge = {
  send(message: { op: string; [key: string]: unknown }): void;
  window(action: "show" | "hide" | "quit", value?: boolean): void;
  window(action: "glass", value: { x: number; y: number; w: number; h: number }[]): void;
  source(): Promise<{
    id: string;
    bounds: { x: number; y: number; width: number; height: number };
    live: boolean;
    picture?: string;
  }>;
  history(): Promise<{ settings?: Settings; models?: Extract<Message, { event: "models" }> }>;
  on(fn: (message: Message) => void): () => void;
};

export const desktop = (window as unknown as { windive: Bridge }).windive;

/** Run `fn` for every message, and replay what a late page missed. */
export function useMessages(fn: (message: Message) => void): void {
  const current = useRef(fn);
  current.current = fn;
  useEffect(() => {
    const off = desktop.on((m) => current.current(m));
    void desktop.history().then((h) => {
      if (h.settings) current.current(h.settings);
      if (h.models) current.current(h.models);
    });
    return off;
  }, []);
}

export const save = (values: Partial<Values>) => desktop.send({ op: "settings", values });

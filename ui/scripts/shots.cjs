// Development only: pictures of each window over a sample desktop, off screen,
// without the engine and without looking at the real desktop.
//   $env:WINDIVE_SHOT = "out-folder"; $env:WINDIVE_WALL = "desktop.png"; npx electron .
const { ipcMain } = require("electron");
const fs = require("node:fs");
const path = require("node:path");

const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

module.exports = async ({ panel, island, overlay, broadcast, app }) => {
  const out = process.env.WINDIVE_SHOT;
  fs.mkdirSync(out, { recursive: true });
  const wall = `data:image/png;base64,${fs.readFileSync(process.env.WINDIVE_WALL).toString("base64")}`;
  const desk = { width: 1536, height: 864 };
  const spots = new Map([
    [panel, { x: (desk.width - 760) / 2, y: desk.height - 48 - 640 - 8, width: 760, height: 640 }],
    [island, { x: (desk.width - 560) / 2, y: desk.height - 48 - 260 - 8, width: 560, height: 260 }],
    [overlay, { x: 0, y: 0, ...desk }],
  ]);
  const far = -6000;
  for (const [w, s] of spots) {
    w.setBounds({ ...s, x: Math.round(s.x + far), y: Math.round(s.y) });
    w.webContents.on("console-message", (e) => console.log("page:", e.message));
  }
  ipcMain.removeHandler("source");
  ipcMain.handle("source", () => ({ id: "", bounds: { x: far, y: 0, ...desk }, live: true, picture: wall }));
  for (const w of [panel, island]) w.webContents.send("event", settings());

  const save = async (w, name) => {
    const image = await w.webContents.capturePage();
    fs.writeFileSync(path.join(out, `${name}.png`), image.toPNG());
    fs.writeFileSync(path.join(out, `${name}.json`), JSON.stringify(spots.get(w)));
  };
  const click = (label) =>
    panel.webContents.executeJavaScript(`document.querySelector('[aria-label^="${label}"]').click()`);
  const step = (kind, text) => broadcast({ event: "step", kind, text });

  broadcast(settings({ consent: true }));
  panel.webContents.send("event", { event: "prepare" });
  await wait(1800);
  await save(panel, "consent");
  broadcast(settings());
  await wait(900);
  await save(panel, "panel");
  broadcast({ event: "models", models: JSON.parse(fs.readFileSync(process.env.WINDIVE_MODELS, "utf8")), error: "" });
  await click("Model");
  await wait(1000);
  await save(panel, "models");
  await click("Model");
  await click("Settings");
  await wait(1000);
  await save(panel, "settings");
  await click("Settings");
  await click("Start Live");
  await wait(900);
  await save(panel, "live");
  await click("Start Live");
  broadcast(settings({ mode: "guide" }));
  step("you", "how do I make the header row stay while I scroll?");
  broadcast({
    event: "answer",
    text: "Freeze the first row, so it stays on top:\n1. Open the **View** tab\n2. Press **Freeze Panes**\n3. Pick `Freeze Top Row`",
  });
  await wait(1000);
  await save(panel, "answer");

  broadcast({ event: "state", name: "listening", detail: "Listening" });
  island.webContents.send("event", { event: "prepare" });
  await wait(1200);
  broadcast({ event: "level", value: 0.8 });
  await wait(350);
  await save(island, "listening");
  broadcast({ event: "state", name: "asking", detail: "Waiting for you" });
  broadcast({ event: "confirm", what: 'Press "Send"', why: 'target is button "Send"' });
  await wait(900);
  await save(island, "confirm");

  overlay.showInactive();
  const show = (verb, args) => broadcast({ event: "show", verb, args, size: [1280, 720] });
  show("step", { n: 1, x: 420, y: 120, label: "View tab" });
  show("box", { x: 560, y: 150, w: 150, h: 60, label: "Freeze Panes" });
  show("arrow", { x1: 820, y1: 320, x2: 720, y2: 215, label: "then here" });
  show("point_at", { x: 640, y: 182, label: "Press this" });
  await wait(1300);
  await save(overlay, "overlay");
  broadcast({ event: "clear" });
  await wait(500);
  broadcast({ event: "dive", x: desk.width / 2, y: 740 });
  for (const [ms, name] of [[420, "dive-1"], [420, "dive-2"], [320, "dive-3"]]) {
    await wait(ms);
    await save(overlay, name);
  }
  app.exit(0);
};

function settings({ consent = false, mode = "drive" } = {}) {
  return {
    event: "settings",
    version: "0.1.0",
    values: {
      provider: "openrouter:qwen/qwen3-vl-30b-a3b-instruct", second_check: true, stt: "auto", language: "", speak: false,
      hotkey: "Ctrl+Space", mode, clap: 2, dive: true, recordable: false, calm: false, live: "gemini-live:gemini-4-live", remember: "Always open links in Chrome",
    },
    extras: [],
    hotkeys: ["Ctrl+Space", "Ctrl+Shift+Space", "F9"],
    vendor: "openrouter",
    needsKey: true,
    hasKey: true,
    keySource: "Saved in Windows Credential Manager",
    sttUsed: "whisper:small",
    speechReady: false,
    speechMB: 250,
    live: {
      models: [{ spec: "gemini-live:gemini-4-live", name: "Gemini 4 Live" }, { spec: "openai-realtime:gpt-realtime-2.1", name: "GPT Realtime 2.1" }],
      vendor: "gemini", who: "Google", hasKey: false, keySource: "No key yet", agreed: false,
    },
    consent: consent
      ? [{
          who: "OpenRouter (and the company that runs the model you picked)",
          gets: ["screenshots of the display you are working on", "your request", "names of on-screen controls", "your voice while you hold the talk key"],
        }]
      : [],
  };
}

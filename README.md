<p align="center"><img src="docs/hero.png" alt="WinDive's smoked glass panel over a spreadsheet, answering a question in three steps" width="900"></p>

<h1 align="center">WinDive</h1>

<p align="center"><b>Talk to your Windows PC. It clicks, types and points for you.</b><br>
Free, open source, and it works with the model you choose.</p>

OpenAI's Skydive lets you talk to your computer while it does the work, on macOS only for now. WinDive is an open-source take on the idea made for Windows, built on the engine of [Freefall](https://github.com/walidboulanouar/freefall), the open alternative for the Mac.

It is not the only one: [Opensky](https://github.com/saadkamal/opensky) also runs on Windows, and on macOS and Linux, with signed downloads and more features today. WinDive's bets are different: it reads the buttons and fields of the app in front and hands them to the model by name, it opens anything in your Start menu, and it is designed for Windows first.

## Install

1. Get `WinDive-Setup-0.1.0.exe` from [Releases](../../releases) (Windows 10 version 2004 or later, 64-bit).
2. The installer is not code-signed yet, so Windows SmartScreen warns you. Compare the file with `SHA256SUMS` on the release page, then choose **More info > Run anyway**.
3. WinDive surfaces at the bottom of your screen. Read what leaves your PC, then agree or pick another model.

**Have a ChatGPT plan?** Install [Codex](https://developers.openai.com/codex), run `codex login` once, and pick ChatGPT in WinDive's model list. No API key; it counts toward your plan's Codex limits. WinDive runs your own Codex with its shell, browser and plugins switched off, and never reads your sign-in.

Otherwise you need one key: [OpenRouter](https://openrouter.ai/keys) gives you every model in the list. Paste it in Settings; it is kept in Windows Credential Manager. No key at all? Run a model on your own PC with [Ollama](https://ollama.com), or pick **Demo**.

## Use it

| Do this | To |
|---|---|
| Hold **Ctrl+Space** and speak | Ask by voice. Let go to start |
| Tap **Ctrl+Space** | Open or hide the panel and type |
| Press **Esc twice** | Stop everything, at once |
| Move the mouse or press a key | Pause it. It carries on when you let go |

Three modes, always one click away:

- **Preview** shows where it would click and what it would type. It touches nothing. This is the default.
- **Do it** uses your mouse and keyboard. It asks first before anything it judges risky, such as sending, deleting or paying.
- **Show me** answers your question and points at the right button on your screen. You do the clicking.

**Live** (the wave button) is one open conversation with Gemini 4 Live or GPT Realtime: it hears you and sees your screen the whole time, and acts while you are still talking. It needs its own key, from [Google AI Studio](https://aistudio.google.com/apikey) or OpenAI, and hands longer jobs to the model you picked for everything else.

"Scroll down", "new tab" or "open Notepad" run without asking a model.

Say **"remember…"** or **"always…"** ("always open links in Chrome") and it keeps that for every request; edit the list in Settings, or say "forget that". Something you add while it works, such as "use my work address", joins the request instead of replacing it.

## Pick any model

The model button lists every model on OpenRouter that can see a screen, with its price. Filter to **Open weights** (Qwen3 VL and others) or **Free**. Also built in: your ChatGPT plan through Codex, OpenAI, Anthropic and Google with your own key, and Ollama, LM Studio or any OpenAI-compatible server. Type `vendor:model` for one that is not listed.

Small and free models make more mistakes. Try a new one in **Preview** first.

## What leaves your PC

Only while a request runs, and only to the company behind the model you picked:

- screenshots of the display you are working on. **The whole display**, so close anything private first
- your request, what you asked it to remember, and the names of buttons and fields in the app in front
- your voice while you hold the talk key, unless you download on-device speech in Settings (250 MB, Whisper)

**Live is different:** while it is on, its company gets your microphone and your whole display all the time, also when you are silent. It ends when you press End, press Esc twice, or after five quiet minutes.

WinDive has no server, no account and no tracking. It tells you who receives what before the first request, and asks again if you switch to another company.

## Safety

- It asks before risky steps, and denies commands that look destructive when typed into a terminal. Those checks read button names and text, so they can miss one. Watch it work.
- Password fields are never read through accessibility and never typed into. They still appear in screenshots the way you see them.
- It cannot act in windows that run as administrator.
- WinDive's own windows are left out of screenshots. To film it, turn on **Show WinDive in recordings** in Settings.
- **Clap to wake** is off. If you turn it on, the microphone stays open; the sound is only checked for claps, in memory, on your PC.

## How it is built

```
Electron + React  ──  JSON lines over stdin/stdout  ──  Python engine
smoked glass UI       (no open port)                    screen, UI Automation, voice, input
                                                        └─ vendor/freefall: planner, safety gate, model adapters
```

- `windive/` is the Windows layer: UI Automation, opening apps, typing one character at a time so Windows 11 apps do not drop any, the talk key, speech and claps.
- `ui/` is the interface. The glass is a WebGL lens over the live desktop: it bends what is behind it, and panels flow together as they open.
- `vendor/freefall/` is Freefall's Python engine, unmodified, at commit `2c67a77` (MIT).

### Build it

You need Python 3.13, [uv](https://docs.astral.sh/uv/) and Node 24.

```powershell
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt -r requirements-dev.txt
cd ui; npm ci; npm run dev
```

`packaging\build.ps1` makes the installer. `.venv\Scripts\python.exe -m pytest` runs the tests; the ones that drive a real desktop are opt-in, see `tests/test_desktop.py`.

## Not there yet

Things Skydive or Freefall on the Mac do and WinDive does not: work in a background window while you use another one, and share a single app instead of the whole display. Issues and pull requests are welcome.

## Credits

Built on [Freefall](https://github.com/walidboulanouar/freefall) by its contributors (MIT). WinDive is an independent project, not affiliated with OpenAI, Freefall or Microsoft. [MIT License](LICENSE).

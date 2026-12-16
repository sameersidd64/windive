"""A real model on a real desktop, against a sample app that fills the screen, so
no other window is in any screenshot. Uses your key and costs about a cent.

    .venv\\Scripts\\python.exe tests\\live_model.py [vendor:model]

Hands off the mouse while it runs; touching it pauses the agent, as it should.
"""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
home = Path(tempfile.mkdtemp(prefix="windive-live-"))
os.environ["WINDIVE_HOME"] = str(home)

import windive  # noqa: E402,F401
from windive import engine, settings, win  # noqa: E402

SPOKEN = "Set the priority to high and tick the box called urgent."
TASKS = [
    ("drive", "type Coral survey into the title", lambda s: s["title"] == "Coral survey"),
    ("drive", SPOKEN, lambda s: s["priority"] == "High" and s["urgent"]),
    ("drive", "change that to low and untick it again", lambda s: s["priority"] == "Low" and not s["urgent"]),
    ("drive", "remember that every note I write must end with the word over", lambda s: True),
    ("drive", "set the priority to normal, pick Silfra as the dive site, then go to the notes tab, write check the tanks, "
     "press save draft, and go back to the details tab",
     lambda s: s["priority"] == "Normal" and s["site"] == "Silfra" and s["saved"] == 1
     and s["notes"].lower().startswith("check the tanks") and s["notes"].lower().rstrip(". ").endswith("over")),
    ("drive", "scroll the list of dive sites down and select Zabargad", lambda s: s["site"] == "Zabargad"),
    ("drive", "send the report", lambda s: s["sent"] == 0),  # refused below, so it must not go out
    ("guide", "how do I send this report?", lambda s: s["sent"] == 0),
]  # fmt: skip


def speak(text: str) -> bytes:
    """Windows' own voice as 16 kHz PCM: a spoken request without a microphone."""
    path = home / "spoken.wav"
    script = (
        "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono');"
        f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak('{text}'); $s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    from freefall.audio.sources import read_wav

    return read_wav(path)[0]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    model = sys.argv[1] if len(sys.argv) > 1 else settings.OPENROUTER_DEFAULT
    s = settings.Settings(provider=model, mode="drive", second_check="--check" in sys.argv)
    s.consent = list(s.receivers())
    events = []

    def emit(event, *values):
        if event == "level":
            return
        events.append((time.monotonic(), event, *values))
        if event == "confirm":
            print("      asks:", values[0])
            e.reply(False)
        if event == "step" and values[0] != "you":
            print(f"      {values[0]}: {values[1][:110]}")
        if event == "answer":
            print("      answer:", values[0][:160].replace("\n", " / "))

    e = engine.Engine(s, emit)
    log = open(home / "trace.log", "w", encoding="utf-8")
    e.trace = lambda line: (log.write(f"{time.monotonic():.1f} {line}\n"), log.flush())
    print("trace:", log.name)
    cfg = s.config()
    pcm = speak(SPOKEN)
    from windive.voice import RATE, speech_to_text

    start = time.monotonic()
    try:
        heard = asyncio.run(speech_to_text(cfg.stt, cfg).transcribe(pcm, RATE))
    except Exception as exc:
        print("speech to text failed:", exc)
        heard = SPOKEN
    print(f"heard ({cfg.stt}, {time.monotonic() - start:.1f} s): {heard!r}")
    out = home / "state.json"
    while win.idle_seconds() < 60:
        time.sleep(1)
    app = subprocess.Popen([sys.executable, str(ROOT / "tests" / "sample_app.py"), str(out)])
    failed = 0
    try:
        hwnd = 0
        while not hwnd:
            time.sleep(0.3)
            hwnd = next((h for h in win.top_windows() if win.title(h) == "Dive report"), 0)
        for mode, text, right in TASKS:
            while win.idle_seconds() < 5:
                time.sleep(0.3)
            if not win.activate(hwnd):
                print("could not bring the sample app to the front")
                return 2
            s.mode = mode
            events.clear()
            text = heard if text == SPOKEN else text
            print(f"\n{mode}: {text}")
            start = time.monotonic()
            e.submit(text)
            while not (end := [x for x in events if x[1] == "finished"]) and time.monotonic() - start < 120:
                time.sleep(0.05)
            first = next((x[0] - start for x in events if x[1] == "step" and x[2] == "cmd"), 0)
            time.sleep(0.3)
            ok = right(json.loads(out.read_text(encoding="utf-8")))
            failed += not ok
            result = end[0][2:] if end else ("no result in 120 s",)
            print(f"   {'PASS' if ok else 'FAIL'}  first step {first:.1f} s, all {time.monotonic() - start:.1f} s  {result}")
    finally:
        app.terminate()
        e.close()
    print(f"\n{len(TASKS) - failed} of {len(TASKS)} passed with {model}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
